"""Integration tests for ChatEngine note isolation, Greeting chip, TasksView Qt smoke, and 500/200 scale."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timedelta
import json
from pathlib import Path
import time

import pytest
from PySide6.QtWidgets import QApplication

from friday.core.address import AddressBook
from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig, TasksSection, WellnessSection
from friday.core.reminders.store import ReminderStore
from friday.core.stats import get_process_ram_mb
from friday.core.tasks.service import TaskService
from friday.core.tasks.store import TaskStore
from friday.desktop.animator import CharacterAnimator
from friday.desktop.bubble import SpeechBubble
from friday.desktop.character import CharacterWidget
from friday.desktop.chat_panel import ChatPanel
from friday.desktop.greeting_controller import GreetingController
from friday.desktop.theme import DARK_PALETTE
from friday.interfaces.llm import ChatMessage, LLMBackend


class _RecordingBackend(LLMBackend):
    def __init__(self, reply: str = "Summary ready.") -> None:
        self.reply = reply
        self.calls: list[list[ChatMessage]] = []

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        self.calls.append(list(messages))
        yield self.reply

    async def unload(self) -> None:
        return None


@pytest.mark.asyncio
async def test_notes_only_enter_llm_prompt_on_explicit_summarize_and_task_completion_events(tmp_path: Path) -> None:
    fixed_now = datetime(2026, 12, 1, 10, 0)
    t_store = TaskStore(tmp_path / "tasks.db")
    r_store = ReminderStore(tmp_path / "wellness.db")
    r_store.initialize(WellnessSection())
    svc = TaskService(t_store, reminder_store=r_store, clock=lambda: fixed_now)
    backend = _RecordingBackend(reply="Your bank note mentions routing check.")
    cfg = AssistantConfig(tasks=TasksSection(enabled=True))
    engine = ChatEngine(backend, config=cfg, task_service=svc)

    try:
        # 1. Rule-based note and task commands do NOT call LLM
        e_note = [ev async for ev in engine.send_message("note: bank account check - fee waived this month")]
        assert e_note[-1].data.get("task_command") is True
        assert backend.calls == []

        e_task = [ev async for ev in engine.send_message("todo: call the bank today 4 pm")]
        assert e_task[-1].data.get("task_command") is True
        assert e_task[-1].data.get("reminder_changed") is True
        assert backend.calls == []

        # 2. Normal LLM question NEVER sees saved notes
        _ = [ev async for ev in engine.send_message("What is 2 plus 2?")]
        assert len(backend.calls) == 1
        normal_prompt = "\n".join(m.content for m in backend.calls[0])
        assert "fee waived this month" not in normal_prompt

        # 3. Explicit "summarize my notes about bank" DOES pass matching note ONLY for that turn
        _ = [ev async for ev in engine.send_message("summarize my notes about bank")]
        assert len(backend.calls) == 2
        sum_prompt = "\n".join(m.content for m in backend.calls[1])
        assert "fee waived this month" in sum_prompt

        # 4. Completing last open due-today task emits task_completed + all_today_done
        e_done = [ev async for ev in engine.send_message("mark 1 done")]
        assert e_done[-1].data.get("task_completed") is True
        assert e_done[-1].data.get("all_today_done") is True
    finally:
        t_store.close()


def test_greeting_tasks_chip_opens_tasks_view_and_offscreen_smoke(tmp_path: Path) -> None:
    qt_app = QApplication.instance() or QApplication([])
    now = datetime(2026, 12, 1, 10, 0)

    t_store = TaskStore(tmp_path / "tasks.db")
    r_store = ReminderStore(tmp_path / "wellness.db")
    r_store.initialize(WellnessSection())
    svc = TaskService(t_store, reminder_store=r_store, clock=lambda: now)

    cfg = AssistantConfig()
    animator = CharacterAnimator()
    character = CharacterWidget(animator=animator, palette=DARK_PALETTE, position_file=tmp_path / "pos.json")
    panel = ChatPanel(DARK_PALETTE)
    bubble = SpeechBubble(DARK_PALETTE)
    addr = AddressBook(names=["boss"], mode="round_robin", frequency="always")

    try:
        t1 = svc.create_task("Call client", due_at=now + timedelta(hours=2))
        t2 = svc.create_task("Submit tax form", due_at=now - timedelta(hours=1))

        gc = GreetingController(
            config=cfg,
            character=character,
            panel=panel,
            bubble=bubble,
            session_state_path=tmp_path / "session.json",
            address_book=addr,
            task_summary_fn=t_store.count_tasks_for_today_badge,
        )
        greeting = gc.trigger_startup_greeting(now=now)
        assert greeting is not None
        assert panel._task_chip_label == "Tasks (2)"
        assert "You have 2 tasks today, boss." in panel._messages[0]["content"]

        # Clicking the "Tasks (2)" chip switches ChatPanel straight to TasksView
        panel.show_chat()
        panel.show()
        qt_app.processEvents()
        panel._chips_wrap.findChildren(type(panel._send_btn))[0].click()
        qt_app.processEvents()
        assert panel._stack.currentWidget() is panel.tasks_view

        # Populate TasksView, badge count, toggle complete, delete, export MD/JSON
        due_today, overdue = t_store.list_due_today_and_overdue(now)
        panel.set_tasks_badge(len(due_today) + len(overdue))
        assert panel._tasks_badge.text() == "2"

        toggled: list[tuple[int, bool]] = []
        deleted: list[int] = []
        panel.tasks_view.task_toggled.connect(lambda tid, done: toggled.append((tid, done)))
        panel.tasks_view.task_deleted.connect(deleted.append)

        panel.tasks_view.set_data(
            t_store.list_tasks(include_done=True),
            t_store.list_notes(),
            due_today_count=len(due_today),
            overdue_count=len(overdue),
        )
        assert "1 today" in panel.tasks_view._summary_lbl.text()
        assert "1 overdue" in panel.tasks_view._summary_lbl.text()

        # Quick add emits signal cleanly
        added: list[str] = []
        panel.tasks_view.task_quick_added.connect(added.append)
        panel.tasks_view._task_input.setText("Buy milk tomorrow 9 am")
        panel.tasks_view._task_add_btn.click()
        assert added == ["Buy milk tomorrow 9 am"]

        # Complete t1 and delete t2 via TaskService and verify UI updates
        svc.complete_task(t1.id, done=True)
        svc.delete_task(t2.id)
        due_after, over_after = t_store.list_due_today_and_overdue(now)
        panel.set_tasks_badge(len(due_after) + len(over_after))
        assert not panel._tasks_badge.isVisible()

        md_out = tmp_path / "export.md"
        json_out = tmp_path / "export.json"
        md_out.write_text(t_store.export_markdown(), encoding="utf-8")
        json_out.write_text(json.dumps(t_store.export_json()), encoding="utf-8")
        assert "Call client" in md_out.read_text(encoding="utf-8")
        assert json.loads(json_out.read_text(encoding="utf-8"))["tasks"][0]["done"] is True
    finally:
        panel.close()
        bubble.close()
        character.close()
        t_store.close()


def test_500_tasks_and_200_notes_resource_and_latency(tmp_path: Path) -> None:
    db_path = tmp_path / "scale_tasks.db"
    store = TaskStore(db_path)
    try:
        conn = store._ensure_conn()
        now = datetime(2026, 12, 1, 9, 0)
        task_rows = [
            (
                f"Task #{i}: follow up on sprint_{i % 25}",
                1 if i % 5 == 0 else 0,
                (now + timedelta(hours=i % 72)).isoformat() if i % 2 == 0 else None,
                (i % 3) + 1,
                "Work" if i % 2 == 0 else "Inbox",
                now.isoformat(),
                now.isoformat() if i % 5 == 0 else None,
                "",
                None,
            )
            for i in range(500)
        ]
        note_rows = [
            (
                f"Note #{i}: meeting memo {i}",
                f"Details for topic_alpha_{i % 30} including bank and budget review #{i}",
                "work, memo",
                now.isoformat(),
                now.isoformat(),
            )
            for i in range(200)
        ]
        with conn:
            conn.executemany(
                """
                INSERT INTO tasks (title, done, due_at, priority, list_name, created_at, completed_at, recurrence, reminder_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                task_rows,
            )
            conn.executemany(
                "INSERT INTO notes (title, body, tags, created_at, updated_at) VALUES (?, ?, ?, ?, ?);",
                note_rows,
            )

        t0 = time.perf_counter()
        tasks = store.list_tasks(include_done=False, limit=500)
        notes = store.search_notes("budget", limit=20)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert len(tasks) == 400
        assert len(notes) == 20
        assert elapsed_ms < 50.0, f"500 tasks + 200 FTS notes query took {elapsed_ms:.2f} ms"
        ram_mb = get_process_ram_mb()
        assert ram_mb < 350.0
    finally:
        store.close()
