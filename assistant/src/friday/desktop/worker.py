"""QThread asyncio worker bridging ChatEngine and Qt UI signals."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
import contextlib
from datetime import datetime
import json
import logging
from pathlib import Path
import threading
from typing import Any

from PySide6.QtCore import QThread, Signal

from friday.core.address import AddressBook
from friday.core.briefing.builder import BriefingService
from friday.core.chat_engine import ChatEngine, PageFetcher
from friday.core.config import AssistantConfig
from friday.core.memory_manager import MemoryManager
from friday.core.reminders.store import ReminderStore
from friday.core.skills.registry import SkillRegistry
from friday.core.stats import (
    StatsMonitor,
    collect_stats,
    format_tooltip_summary,
    unload_loaded_model,
)
from friday.core.tasks.parser import parse_relative_datetime
from friday.core.tasks.service import TaskService
from friday.core.tools.runner import ConfirmDecision, ToolRunner
from friday.interfaces.llm import LLMBackend
from friday.interfaces.search import SearchProvider


class ChatWorker(QThread):
    """Runs a dedicated asyncio event loop in a worker thread for Friday."""

    status_changed = Signal(dict)
    token_received = Signal(str)
    sources_received = Signal(list)
    turn_finished = Signal(dict)
    error_occurred = Signal(str)
    status_snapshot = Signal(dict)
    stats_sampled = Signal(object)
    tooltip_sampled = Signal(str)
    memory_freed = Signal(bool)
    reminders_updated = Signal()
    address_changed = Signal()
    memories_updated = Signal()
    tasks_updated = Signal()
    tasks_snapshot_ready = Signal(list, list, int, int, int)  # tasks, notes, due_today, overdue, badge_count
    task_action_completed = Signal(dict)
    tasks_status_message = Signal(str)
    briefing_ready = Signal(object)
    tool_permission_requested = Signal(str, str, bool)  # tool_name, args_json, can_always_allow
    chat_cleared = Signal()

    def __init__(
        self,
        backend: LLMBackend,
        *,
        search_provider: SearchProvider | None = None,
        config: AssistantConfig | None = None,
        page_fetcher: PageFetcher | None = None,
        logger: logging.Logger | None = None,
        reminder_store: ReminderStore | None = None,
        address_book: AddressBook | None = None,
        memory_manager: MemoryManager | None = None,
        task_service: TaskService | None = None,
        briefing_service: BriefingService | None = None,
        tool_runner: ToolRunner | None = None,
        skill_registry: SkillRegistry | None = None,
        user_config_path: Path | None = None,
        parent: Any | None = None,
    ) -> None:
        super().__init__(parent)
        cfg = config or AssistantConfig()
        self._perm_event = threading.Event()
        self._perm_decision: ConfirmDecision = "deny"
        self.engine = ChatEngine(
            backend,
            search_provider=search_provider,
            config=cfg,
            page_fetcher=page_fetcher,
            logger=logger,
            reminder_store=reminder_store,
            address_book=address_book,
            memory_manager=memory_manager,
            task_service=task_service,
            briefing_service=briefing_service,
            tool_runner=tool_runner,
            tool_confirm_cb=self._confirm_tool if (tool_runner is not None or skill_registry is not None) else None,
            skill_registry=skill_registry,
            user_config_path=user_config_path,
            on_address_changed=self.address_changed.emit,
            on_memory_changed=self.memories_updated.emit,
            on_tasks_changed=self.tasks_updated.emit,
        )
        self._stats_monitor = StatsMonitor(
            host=self.engine.ollama_host,
            history_size=cfg.stats.history_samples,
        )
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_ready = threading.Event()
        self._active_task: asyncio.Task[None] | None = None
        self._web_search_enabled = True

    def set_web_search_enabled(self, enabled: bool) -> None:
        """Toggle web search for subsequent turns."""
        self._web_search_enabled = bool(enabled)

    def run(self) -> None:
        """Start the dedicated asyncio event loop inside this QThread."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._loop_ready.set()
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()
            self._loop = None

    def _submit(self, coro: Coroutine[Any, Any, Any]) -> None:
        self._loop_ready.wait(timeout=5.0)
        if self._loop is None or self._loop.is_closed():
            coro.close()
            return
        asyncio.run_coroutine_threadsafe(coro, self._loop)

    def send_message(self, text: str) -> None:
        """Schedule a streaming chat turn on the worker asyncio loop."""
        self._submit(self._run_turn(text, self._web_search_enabled))

    def stop_generation(self) -> None:
        """Cancel the currently running chat turn if active."""
        if self._loop is None or self._loop.is_closed():
            return

        def _cancel() -> None:
            if self._active_task is not None and not self._active_task.done():
                self._active_task.cancel()

        self._loop.call_soon_threadsafe(_cancel)

    def new_chat(self) -> None:
        """Cancel any active turn and clear conversation history."""
        self._submit(self._clear_chat())

    def check_status(self) -> None:
        """Fetch process + Ollama status on demand and emit status_snapshot."""
        self._submit(self._fetch_status())

    def request_stats_sample(self) -> None:
        """Sample live Friday/Ollama/system metrics on the worker loop."""
        self._submit(self._sample_stats())

    def request_tooltip_sample(self) -> None:
        """Take one on-demand sample for the character hover tooltip."""
        self._submit(self._sample_tooltip())

    def clear_stats_history(self) -> None:
        """Discard cached sparkline history when stats view closes."""
        self._stats_monitor.clear_history()

    def free_ollama_memory(self, model_name: str) -> None:
        """Ask Ollama to unload ``model_name`` now (keep_alive=0), then refresh stats."""
        self._submit(self._free_memory_and_refresh(model_name))

    def resolve_tool_permission(self, decision: str) -> None:
        """Unblock pending tool confirmation from the UI thread."""
        self._perm_decision = (
            decision if decision in {"allow_once", "always_allow", "deny"} else "deny"  # type: ignore[assignment]
        )
        self._perm_event.set()

    async def _confirm_tool(self, tool: Any, args: dict[str, Any], can_always_allow: bool) -> ConfirmDecision:
        self._perm_event.clear()
        self._perm_decision = "deny"
        self.tool_permission_requested.emit(
            tool.name,
            json.dumps(args, ensure_ascii=False),
            bool(can_always_allow),
        )
        await asyncio.to_thread(self._perm_event.wait, 60.0)
        return self._perm_decision

    def request_briefing(self, force_refresh: bool = False) -> None:
        """Fetch/assemble daily briefing on the worker thread (off UI thread)."""
        if not self.isRunning() and self._loop is None:
            return
        self._submit(self._fetch_briefing(force_refresh))

    async def _fetch_briefing(self, force_refresh: bool) -> None:
        svc = self.engine.briefing_service
        if svc is None:
            return
        data = await svc.build_briefing(force_refresh=force_refresh)
        self.briefing_ready.emit(data)

    def request_tasks_snapshot(self, include_done: bool = True, note_query: str = "") -> None:
        """Load tasks, notes, and counts off the UI thread."""
        if not self.isRunning() and self._loop is None:
            return
        self._submit(self._load_tasks_snapshot(include_done, note_query))

    def add_task_quick(self, raw_text: str, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._add_task_quick(raw_text, include_done, note_query))

    def toggle_task(self, task_id: int, done: bool, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._toggle_task(task_id, done, include_done, note_query))

    def snooze_task(self, task_id: int, minutes: int = 10, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._snooze_task(task_id, minutes, include_done, note_query))

    def delete_task(self, task_id: int, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._delete_task(task_id, include_done, note_query))

    def complete_task_by_reminder(self, reminder_id: int, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._complete_task_by_reminder(reminder_id, include_done, note_query))

    def snooze_task_by_reminder(self, reminder_id: int, minutes: int = 10, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._snooze_task_by_reminder(reminder_id, minutes, include_done, note_query))

    def add_note_quick(self, raw_text: str, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._add_note_quick(raw_text, include_done, note_query))

    def edit_note(self, note_id: int, title: str, body: str, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._edit_note(note_id, title, body, include_done, note_query))

    def delete_note(self, note_id: int, include_done: bool = True, note_query: str = "") -> None:
        self._submit(self._delete_note(note_id, include_done, note_query))

    def export_tasks_notes(self, fmt: str, file_path: str) -> None:
        self._submit(self._export_tasks_notes(fmt, file_path))

    async def _emit_tasks_snapshot(self, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return

        def _read() -> tuple[list[Any], list[Any], int, int, int]:
            tasks = svc.store.list_tasks(include_done=include_done, limit=500)
            notes = svc.store.list_notes(query=note_query, limit=500)
            due_today, overdue = svc.store.count_due_today_and_overdue(datetime.now())
            return tasks, notes, due_today, overdue, due_today + overdue

        tasks, notes, due_today, overdue, badge = await asyncio.to_thread(_read)
        self.tasks_snapshot_ready.emit(tasks, notes, due_today, overdue, badge)

    async def _load_tasks_snapshot(self, include_done: bool, note_query: str) -> None:
        await self._emit_tasks_snapshot(include_done, note_query)

    async def _add_task_quick(self, raw_text: str, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return

        def _do() -> bool:
            due_at, recurrence, clean_title = parse_relative_datetime(raw_text, now=svc._clock())
            title = clean_title.strip(" ,.;:-") or raw_text.strip()
            t = svc.create_task(title, due_at=due_at, recurrence=recurrence)
            return t.reminder_id is not None

        has_rem = await asyncio.to_thread(_do)
        if has_rem:
            self.reminders_updated.emit()
        self.tasks_updated.emit()
        await self._emit_tasks_snapshot(include_done, note_query)

    async def _toggle_task(self, task_id: int, done: bool, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return
        res = await asyncio.to_thread(svc.complete_task, task_id, done=done)
        self.reminders_updated.emit()
        self.tasks_updated.emit()
        if res is not None and done:
            self.task_action_completed.emit({"completed": True, "all_today_done": res.all_today_done})
        await self._emit_tasks_snapshot(include_done, note_query)

    async def _snooze_task(self, task_id: int, minutes: int, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return
        await asyncio.to_thread(svc.snooze_task, task_id, minutes=minutes)
        self.reminders_updated.emit()
        self.tasks_updated.emit()
        await self._emit_tasks_snapshot(include_done, note_query)

    async def _delete_task(self, task_id: int, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return
        await asyncio.to_thread(svc.delete_task, task_id)
        self.reminders_updated.emit()
        self.tasks_updated.emit()
        await self._emit_tasks_snapshot(include_done, note_query)

    async def _complete_task_by_reminder(self, reminder_id: int, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return
        res = await asyncio.to_thread(svc.complete_by_reminder_id, reminder_id)
        if res is not None:
            self.tasks_updated.emit()
            self.task_action_completed.emit({"completed": True, "all_today_done": res.all_today_done})
            await self._emit_tasks_snapshot(include_done, note_query)

    async def _snooze_task_by_reminder(self, reminder_id: int, minutes: int, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return
        updated = await asyncio.to_thread(svc.snooze_by_reminder_id, reminder_id, minutes=minutes)
        if updated is not None:
            self.tasks_updated.emit()
            await self._emit_tasks_snapshot(include_done, note_query)

    async def _add_note_quick(self, raw_text: str, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return

        def _do() -> None:
            parts = raw_text.strip()
            tags = [w[1:] for w in parts.split() if w.startswith("#") and len(w) > 1]
            clean = " ".join(w for w in parts.split() if not w.startswith("#")).strip()
            if " - " in clean:
                t, b = clean.split(" - ", 1)
            else:
                t, b = clean, ""
            svc.store.add_note(t.strip() or clean, body=b.strip(), tags=tags)

        await asyncio.to_thread(_do)
        self.tasks_updated.emit()
        await self._emit_tasks_snapshot(include_done, note_query)

    async def _edit_note(self, note_id: int, title: str, body: str, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return
        await asyncio.to_thread(svc.store.update_note, note_id, title=title, body=body)
        self.tasks_updated.emit()
        await self._emit_tasks_snapshot(include_done, note_query)

    async def _delete_note(self, note_id: int, include_done: bool, note_query: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return
        await asyncio.to_thread(svc.store.delete_note, note_id)
        self.tasks_updated.emit()
        await self._emit_tasks_snapshot(include_done, note_query)

    async def _export_tasks_notes(self, fmt: str, file_path: str) -> None:
        svc = self.engine.task_service
        if svc is None:
            return

        def _write() -> None:
            target = Path(file_path)
            if fmt == "md":
                target.write_text(svc.store.export_markdown(), encoding="utf-8")
            else:
                target.write_text(
                    json.dumps(svc.store.export_json(), indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )

        await asyncio.to_thread(_write)
        self.tasks_status_message.emit(f"Exported {fmt.upper()} to {Path(file_path).name}.")

    async def _sample_stats(self) -> None:
        snapshot = await self._stats_monitor.sample(
            last_reply=self.engine.last_reply_stats,
            record_history=True,
        )
        self.stats_sampled.emit(snapshot)

    async def _sample_tooltip(self) -> None:
        snapshot = await self._stats_monitor.sample(
            last_reply=self.engine.last_reply_stats,
            record_history=False,
        )
        self.tooltip_sampled.emit(format_tooltip_summary(snapshot))

    async def _free_memory_and_refresh(self, model_name: str) -> None:
        ok = await unload_loaded_model(self.engine.ollama_host, model_name)
        self.memory_freed.emit(ok)
        await self._sample_stats()

    async def _clear_chat(self) -> None:
        if self._active_task is not None and not self._active_task.done():
            self._active_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._active_task
        self.engine.clear()
        self.chat_cleared.emit()

    async def _fetch_status(self) -> None:
        stats = await collect_stats(self.engine.ollama_host)
        loaded = stats.ollama_models[0].name if stats.ollama_models else None
        self.status_snapshot.emit(
            {
                "model": self.engine.model_name,
                "ollama_reachable": stats.ollama_reachable,
                "loaded_model": loaded,
                "ram_mb": round(stats.process.ram_mb, 1),
            }
        )

    async def _run_turn(self, text: str, web_search: bool) -> None:
        if self._active_task is not None and not self._active_task.done():
            self._active_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._active_task

        task = asyncio.current_task()
        self._active_task = task
        gen = self.engine.send_message(text, web_search=web_search)
        had_error = False
        try:
            async for event in gen:
                if event.type == "status":
                    self.status_changed.emit(dict(event.data))
                elif event.type == "token":
                    self.token_received.emit(str(event.data.get("text", "")))
                elif event.type == "sources":
                    self.sources_received.emit(list(event.data.get("items") or []))
                elif event.type == "error":
                    had_error = True
                    self.error_occurred.emit(
                        str(event.data.get("message") or "Ollama isn't running.")
                    )
                elif event.type == "done":
                    if event.data.get("reminder_command") or event.data.get("reminder_changed"):
                        self.reminders_updated.emit()
                    if event.data.get("memory_command"):
                        self.memories_updated.emit()
                    if event.data.get("tasks_modified") or event.data.get("notes_modified"):
                        self.tasks_updated.emit()
                    if event.data.get("task_completed"):
                        self.task_action_completed.emit(
                            {
                                "completed": True,
                                "all_today_done": bool(event.data.get("all_today_done", False)),
                            }
                        )
                    self.turn_finished.emit({**event.data, "cancelled": False})
        except asyncio.CancelledError:
            self.turn_finished.emit({"reply": "", "cancelled": True})
        except Exception as exc:
            if not had_error:
                self.error_occurred.emit(f"{type(exc).__name__}: {exc}")
        finally:
            with contextlib.suppress(Exception):
                await gen.aclose()
            if self._active_task is task:
                self._active_task = None

    def shutdown(self) -> None:
        """Extract session memories, stop active turn, unload backend, and close DB."""
        if self._loop is None or self._loop.is_closed():
            if self.engine.memory_manager is not None and self.engine.memory_manager.store is not None:
                with contextlib.suppress(Exception):
                    self.engine.memory_manager.store.close()
            if self.engine.task_service is not None:
                with contextlib.suppress(Exception):
                    self.engine.task_service.store.close()
            return

        async def _teardown() -> None:
            if self._active_task is not None and not self._active_task.done():
                self._active_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._active_task
            with contextlib.suppress(Exception):
                await self.engine.extract_session_memories()
            with contextlib.suppress(Exception):
                await self.engine.backend.unload()

        fut = asyncio.run_coroutine_threadsafe(_teardown(), self._loop)
        with contextlib.suppress(Exception):
            fut.result(timeout=4.0)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self.wait(3000)
        if self.engine.memory_manager is not None and self.engine.memory_manager.store is not None:
            with contextlib.suppress(Exception):
                self.engine.memory_manager.store.close()
        if self.engine.task_service is not None:
            with contextlib.suppress(Exception):
                self.engine.task_service.store.close()
        if self.engine.tool_runner is not None and self.engine.tool_runner.audit_log is not None:
            with contextlib.suppress(Exception):
                self.engine.tool_runner.audit_log.close()
