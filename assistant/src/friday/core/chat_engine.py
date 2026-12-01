"""Reusable single-turn chat engine yielding structured events (no UI/CLI coupling)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from pathlib import Path
import time
from typing import Any, Literal

from friday.core.address import (
    AddressBook,
    execute_address_command,
    parse_address_command,
)
from friday.core.briefing.builder import BriefingService, parse_briefing_command
from friday.core.cache import SearchCache
from friday.core.config import AssistantConfig, build_system_prompt
from friday.core.conversation import ConversationManager
from friday.core.greetings import format_error_message, match_smalltalk
from friday.core.grounding import build_grounded_messages
from friday.core.memory_manager import MemoryManager, parse_memory_command
from friday.core.prompt_builder import inject_memories_into_messages
from friday.core.query_rewriter import rewrite_query
from friday.core.reminders.parser import execute_reminder_command, parse_reminder_command
from friday.core.reminders.store import ReminderStore
from friday.core.router import route_message
from friday.core.skills.registry import SkillRegistry
from friday.core.stats import LastReplyMetrics
from friday.core.tasks.parser import parse_note_summarize_request, parse_task_note_command
from friday.core.tasks.service import TaskService
from friday.core.tools.intent import parse_llm_tool_call, parse_tool_intent
from friday.core.tools.runner import ConfirmCallback, ToolRunner
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import PageContent, SearchError, SearchProvider, SearchResult

ChatEventType = Literal["status", "token", "sources", "done", "error"]
PageFetcher = Callable[..., Awaitable[list[PageContent]]]


@dataclass(frozen=True, slots=True)
class ChatEvent:
    """Single streamed event produced during a chat turn."""

    type: ChatEventType
    data: dict[str, Any] = field(default_factory=dict)


async def _run_reminder_cmd(cmd: Any, store: ReminderStore, wellness_cfg: Any) -> str:
    import asyncio

    return await asyncio.to_thread(execute_reminder_command, cmd, store, wellness_cfg)


async def _default_page_fetcher(
    results: Sequence[SearchResult],
    *,
    timeout: float,
    max_bytes: int,
    max_chars: int,
) -> list[PageContent]:
    from friday.plugins.search.reader import fetch_all_pages

    return await fetch_all_pages(
        results,
        timeout=timeout,
        max_bytes=max_bytes,
        max_chars=max_chars,
    )


class ChatEngine:
    """Orchestrates routing, search, grounding, history, and streaming per turn."""

    def __init__(
        self,
        backend: LLMBackend,
        *,
        search_provider: SearchProvider | None = None,
        config: AssistantConfig | None = None,
        cache: SearchCache | None = None,
        page_fetcher: PageFetcher | None = None,
        system_prompt: str | None = None,
        logger: logging.Logger | None = None,
        reminder_store: ReminderStore | None = None,
        address_book: AddressBook | None = None,
        user_config_path: Path | None = None,
        on_address_changed: Callable[[], None] | None = None,
        memory_manager: MemoryManager | None = None,
        on_memory_changed: Callable[[], None] | None = None,
        task_service: TaskService | None = None,
        on_tasks_changed: Callable[[], None] | None = None,
        briefing_service: BriefingService | None = None,
        tool_runner: ToolRunner | None = None,
        tool_confirm_cb: ConfirmCallback | None = None,
        skill_registry: SkillRegistry | None = None,
    ) -> None:
        self.backend = backend
        self.search_provider = search_provider
        self.config = config or AssistantConfig()
        self.fetcher = page_fetcher or _default_page_fetcher
        self.logger = logger or logging.getLogger("friday")
        self.reminder_store = reminder_store
        self._user_config_path = user_config_path
        self._on_address_changed = on_address_changed
        self.memory_manager = memory_manager
        self._on_memory_changed = on_memory_changed
        self.task_service = task_service
        self._on_tasks_changed = on_tasks_changed
        self.briefing_service = briefing_service
        self.tool_runner = tool_runner
        self.tool_confirm_cb = tool_confirm_cb
        self.skill_registry = skill_registry
        self._session_started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        self.address_book = address_book or AddressBook(
            names=self.config.persona.resolved_address_names(),
            mode=self.config.persona.address_mode,
            frequency=self.config.persona.address_frequency,
        )

        self.persona_name = self.config.persona.name
        self._system_prompt = (
            system_prompt
            if system_prompt is not None
            else build_system_prompt(self.persona_name)
        )

        active_llm_cfg = self.config.plugins.llm.get_backend_configs().get(
            self.config.plugins.llm.active
        )
        self._num_ctx = (
            active_llm_cfg.num_ctx if active_llm_cfg is not None else self.config.llm.num_ctx
        )
        self.ollama_host = (
            active_llm_cfg.host if active_llm_cfg is not None else "http://localhost:11434"
        )
        self.model_name = (
            active_llm_cfg.model if active_llm_cfg is not None else "llama3.2:3b"
        )

        self.cache = cache or SearchCache(ttl_seconds=float(self.config.search.cache_ttl))
        self.conversation = self._make_conversation()
        self.last_reply_stats = LastReplyMetrics()

    def _make_conversation(self) -> ConversationManager:
        return ConversationManager(
            num_ctx=self._num_ctx,
            system_prompt=self._system_prompt,
        )

    def clear(self) -> None:
        """Reset conversation history while preserving configuration and cache."""
        self.conversation = self._make_conversation()

    def load_history(self, messages: Sequence[ChatMessage]) -> None:
        """Replace in-memory history with client-provided turns (not persisted on server)."""
        self.conversation = self._make_conversation()
        for msg in messages:
            if msg.role == "user":
                self.conversation.add_user_message(msg.content)
            elif msg.role == "assistant":
                self.conversation.add_assistant_message(msg.content)

    def get_history(self) -> list[ChatMessage]:
        """Return current conversation messages."""
        return self.conversation.get_messages()

    def _notify_address_changed(self) -> None:
        if self._on_address_changed is not None:
            self._on_address_changed()

    def _with_turn_address_prompt(self, prompt_messages: Sequence[ChatMessage]) -> list[ChatMessage]:
        """Inject per-turn rotated address guidance into a fresh system message copy."""
        msgs = list(prompt_messages)
        instr = self.address_book.build_llm_address_instruction()
        if not instr:
            return msgs
        self._notify_address_changed()
        if msgs and msgs[0].role == "system":
            msgs[0] = ChatMessage(role="system", content=f"{msgs[0].content} {instr}")
        else:
            msgs.insert(0, ChatMessage(role="system", content=instr))
        return msgs

    async def _stream_answer(
        self,
        prompt_messages: Sequence[ChatMessage],
        user_text: str,
        *,
        sources: Sequence[PageContent] = (),
    ) -> AsyncIterator[ChatEvent]:
        import asyncio

        started = time.perf_counter()
        chunks: list[str] = []
        base_messages: Sequence[ChatMessage] = prompt_messages
        if self.memory_manager is not None and self.config.memory.enabled:
            retrieved = await asyncio.to_thread(self.memory_manager.retrieve, user_text)
            if retrieved:
                base_messages = inject_memories_into_messages(
                    base_messages,
                    retrieved,
                    token_budget=self.config.memory.token_budget,
                )
        turn_messages = self._with_turn_address_prompt(base_messages)
        try:
            async for chunk in self.backend.chat(turn_messages, stream=True):
                chunks.append(chunk)
                yield ChatEvent(type="token", data={"text": chunk})
        except Exception as exc:
            self.logger.error("LLM generation failed (%s): %s", type(exc).__name__, exc)
            detail_low = f"{type(exc).__name__}: {exc}".lower()
            is_conn = any(
                tok in detail_low
                for tok in ("connecterror", "connectionerror", "connection refused", "connecttimeout", "failed to connect")
            )
            is_missing_model = "not found" in detail_low or "404" in detail_low
            if is_conn:
                err_msg = format_error_message(
                    "Ollama isn't running.",
                    address_book=self.address_book,
                    ollama_offline=True,
                )
            elif is_missing_model:
                err_msg = format_error_message(
                    f"model '{self.model_name}' wasn't found. Run: ollama pull {self.model_name}",
                    address_book=self.address_book,
                    ollama_offline=False,
                )
            else:
                err_msg = format_error_message(
                    f"Ollama error: {exc}",
                    address_book=self.address_book,
                    ollama_offline=False,
                )
            self._notify_address_changed()
            yield ChatEvent(
                type="error",
                data={
                    "message": err_msg,
                    "detail": f"{type(exc).__name__}: {exc}",
                },
            )
            return

        reply = "".join(chunks)
        elapsed = time.perf_counter() - started
        tok_per_sec: float
        metrics_fn = getattr(self.backend, "last_generation_metrics", None)
        eval_pair = metrics_fn() if callable(metrics_fn) else None
        if eval_pair is not None and eval_pair[1] > 0:
            tok_per_sec = float(eval_pair[0]) / (float(eval_pair[1]) / 1_000_000_000.0)
        else:
            est_tokens = max(1, round(len(reply) / 4)) if reply else 0
            tok_per_sec = est_tokens / max(elapsed, 1e-6)

        self.last_reply_stats = LastReplyMetrics(
            response_time_s=elapsed,
            tokens_per_sec=tok_per_sec,
        )

        # Commit only plain user question + assistant answer (never search dumps).
        self.conversation.add_user_message(user_text)
        self.conversation.add_assistant_message(reply)

        if sources:
            yield ChatEvent(
                type="sources",
                data={
                    "items": [{"title": s.title, "url": s.url} for s in sources],
                },
            )

        yield ChatEvent(
            type="done",
            data={
                "reply": reply,
                "elapsed": elapsed,
                "tokens_per_sec": tok_per_sec,
            },
        )

    async def _stream_fallback_answer(
        self,
        user_text: str,
        *,
        reason: str,
        error_detail: str | None = None,
    ) -> AsyncIterator[ChatEvent]:
        yield ChatEvent(
            type="status",
            data={
                "phase": "fallback",
                "reason": reason,
                "message": f"{reason} Answering from my own knowledge (may be out of date).",
                "error": error_detail,
            },
        )
        history = self.conversation.get_messages()
        fallback_messages = list(history)
        if fallback_messages and fallback_messages[0].role == "system":
            fallback_messages[0] = ChatMessage(
                role="system",
                content=(
                    f"{fallback_messages[0].content} "
                    "Live web search failed; answer from your own knowledge and briefly note "
                    "that your answer may be out of date if the topic is time-sensitive."
                ),
            )
        fallback_messages.append(ChatMessage(role="user", content=user_text))

        async for event in self._stream_answer(fallback_messages, user_text):
            yield event

    async def send_message(
        self,
        user_text: str,
        *,
        web_search: bool = True,
    ) -> AsyncIterator[ChatEvent]:
        """Process one user turn and yield status, token, sources, done, or error events."""
        stripped = user_text.strip()
        if not stripped:
            yield ChatEvent(type="done", data={"reply": "", "elapsed": 0.0, "tokens_per_sec": 0.0})
            return

        if self.reminder_store is not None:
            cmd = parse_reminder_command(stripped)
            if cmd is not None:
                confirmation = await _run_reminder_cmd(
                    cmd,
                    self.reminder_store,
                    self.config.wellness,
                )
                yield ChatEvent(
                    type="status",
                    data={"phase": "reminder_command", "action": cmd.action},
                )
                yield ChatEvent(type="token", data={"text": confirmation})
                # Reminders NEVER enter the LLM conversation history or memory.
                yield ChatEvent(
                    type="done",
                    data={
                        "reply": confirmation,
                        "elapsed": 0.0,
                        "tokens_per_sec": 0.0,
                        "reminder_command": True,
                    },
                )
                return

        addr_cmd = parse_address_command(stripped)
        if addr_cmd is not None:
            confirmation = execute_address_command(
                addr_cmd,
                self.address_book,
                self.config.persona,
                user_config_path=self._user_config_path,
            )
            self._notify_address_changed()
            yield ChatEvent(
                type="status",
                data={"phase": "address_command", "action": addr_cmd.action},
            )
            yield ChatEvent(type="token", data={"text": confirmation})
            yield ChatEvent(
                type="done",
                data={
                    "reply": confirmation,
                    "elapsed": 0.0,
                    "tokens_per_sec": 0.0,
                    "address_command": True,
                },
            )
            return

        if self.memory_manager is not None:
            mem_cmd = parse_memory_command(stripped)
            if mem_cmd is not None:
                import asyncio

                reply = await asyncio.to_thread(self.memory_manager.handle_command, mem_cmd)
                if mem_cmd.action in {"remember", "forget"} and self._on_memory_changed is not None:
                    self._on_memory_changed()
                yield ChatEvent(
                    type="status",
                    data={"phase": "memory_command", "action": mem_cmd.action},
                )
                yield ChatEvent(type="token", data={"text": reply})
                yield ChatEvent(
                    type="done",
                    data={
                        "reply": reply,
                        "elapsed": 0.0,
                        "tokens_per_sec": 0.0,
                        "memory_command": True,
                    },
                )
                return

        if self.task_service is not None and self.config.tasks.enabled:
            task_cmd = parse_task_note_command(stripped, now=self.task_service._clock())
            if task_cmd is not None:
                import asyncio

                reply, task_meta = await asyncio.to_thread(
                    self.task_service.execute_command,
                    task_cmd,
                    address_book=self.address_book,
                )
                self._notify_address_changed()
                if (
                    (task_meta.get("tasks_modified") or task_meta.get("notes_modified"))
                    and self._on_tasks_changed is not None
                ):
                    self._on_tasks_changed()
                yield ChatEvent(
                    type="status",
                    data={"phase": "task_command", **task_meta},
                )
                yield ChatEvent(type="token", data={"text": reply})
                yield ChatEvent(
                    type="done",
                    data={
                        "reply": reply,
                        "elapsed": 0.0,
                        "tokens_per_sec": 0.0,
                        "task_command": True,
                        **task_meta,
                    },
                )
                return

        if self.briefing_service is not None and self.config.briefing.enabled:
            b_cmd = parse_briefing_command(stripped)
            if b_cmd is not None:
                reply, b_meta = await self.briefing_service.handle_chat_command(b_cmd)
                self._notify_address_changed()
                yield ChatEvent(
                    type="status",
                    data={"phase": "briefing_command", **b_meta},
                )
                yield ChatEvent(type="token", data={"text": reply})
                yield ChatEvent(
                    type="done",
                    data={
                        "reply": reply,
                        "elapsed": 0.0,
                        "tokens_per_sec": 0.0,
                        "briefing_command": True,
                        **b_meta,
                    },
                )
                return

        if self.tool_runner is not None and self.config.tools.enabled:
            tool_intent = parse_tool_intent(stripped)
            if tool_intent is None and self.config.tools.native_tool_calling:
                tool_intent = await parse_llm_tool_call(
                    self.backend,
                    stripped,
                    self.tool_runner.registry.ollama_tool_schemas(),
                )
            if tool_intent is not None:
                res = await self.tool_runner.execute(
                    tool_intent.tool_name,
                    tool_intent.args,
                    confirm_cb=self.tool_confirm_cb,
                )
                yield ChatEvent(
                    type="status",
                    data={"phase": "tool_command", "tool": tool_intent.tool_name, "ok": res.ok},
                )
                yield ChatEvent(type="token", data={"text": res.output})
                yield ChatEvent(
                    type="done",
                    data={
                        "reply": res.output,
                        "elapsed": 0.0,
                        "tokens_per_sec": 0.0,
                        "tool_command": True,
                        "reminder_changed": tool_intent.tool_name == "set_timer" and res.ok,
                    },
                )
                return

        if self.skill_registry is not None:
            skill_match = self.skill_registry.match(stripped)
            if skill_match is not None:
                sk = skill_match.skill
                if (
                    sk.risk_level in {"write", "system"}
                    and self.config.tools.require_confirmation
                    and self.tool_confirm_cb is not None
                ):
                    from friday.interfaces.tool import Tool

                    class _SkillToolProxy(Tool):
                        name = sk.name
                        description = f"Run skill {sk.name}"
                        risk_level = sk.risk_level

                        async def run(self, a: dict[str, Any]) -> Any:
                            return await sk.run(a)

                    decision = await self.tool_confirm_cb(
                        _SkillToolProxy(),
                        skill_match.args,
                        sk.risk_level == "write",
                    )
                    if decision == "deny":
                        msg = f"Cancelled '{sk.name}'."
                        yield ChatEvent(type="status", data={"phase": "skill_command", "skill": sk.name})
                        yield ChatEvent(type="token", data={"text": msg})
                        yield ChatEvent(type="done", data={"reply": msg, "elapsed": 0.0, "tokens_per_sec": 0.0, "skill_command": True})
                        return

                sk_res = await sk.run(skill_match.args)
                yield ChatEvent(type="status", data={"phase": "skill_command", "skill": sk.name})
                yield ChatEvent(type="token", data={"text": sk_res.output})
                yield ChatEvent(
                    type="done",
                    data={"reply": sk_res.output, "elapsed": 0.0, "tokens_per_sec": 0.0, "skill_command": True},
                )
                return

        if self.config.smalltalk.enabled:
            st_match = match_smalltalk(
                stripped,
                persona_name=self.persona_name,
                address_book=self.address_book,
            )
            if st_match is not None:
                self._notify_address_changed()
                yield ChatEvent(
                    type="status",
                    data={
                        "phase": "smalltalk",
                        "animation": st_match.animation,
                        "intent": st_match.intent,
                    },
                )
                yield ChatEvent(type="token", data={"text": st_match.reply})
                self.conversation.add_user_message(stripped)
                self.conversation.add_assistant_message(st_match.reply)
                yield ChatEvent(
                    type="done",
                    data={
                        "reply": st_match.reply,
                        "elapsed": 0.0,
                        "tokens_per_sec": 0.0,
                        "smalltalk": True,
                    },
                )
                return

        if self.task_service is not None and self.config.tasks.enabled:
            note_topic = parse_note_summarize_request(stripped)
            if note_topic is not None:
                import asyncio

                matched_notes = await asyncio.to_thread(
                    self.task_service.store.search_notes if note_topic else self.task_service.store.list_notes,
                    note_topic,
                ) if note_topic else await asyncio.to_thread(self.task_service.store.list_notes)
                if not matched_notes:
                    empty_msg = (
                        f"You don't have any saved notes matching '{note_topic}'."
                        if note_topic
                        else "You don't have any saved notes yet."
                    )
                    yield ChatEvent(type="status", data={"phase": "task_command", "action": "summarize_notes"})
                    yield ChatEvent(type="token", data={"text": empty_msg})
                    yield ChatEvent(
                        type="done",
                        data={
                            "reply": empty_msg,
                            "elapsed": 0.0,
                            "tokens_per_sec": 0.0,
                            "task_command": True,
                        },
                    )
                    return
                note_lines = "\n".join(
                    f"- {n.title}: {n.body}".strip() for n in matched_notes[:15]
                )
                sum_messages = [
                    ChatMessage(
                        role="system",
                        content=(
                            f"{self._system_prompt}\n\n"
                            "Summarize only the following user notes requested in this turn:\n"
                            f"{note_lines}"
                        ),
                    ),
                    ChatMessage(role="user", content=stripped),
                ]
                async for event in self._stream_answer(sum_messages, stripped):
                    yield event
                return

        if not web_search or self.search_provider is None:
            route = "CHAT"
        else:
            route = await route_message(
                stripped,
                keywords=self.config.router.keywords,
                backend=self.backend,
                use_llm_fallback=self.config.router.use_llm_fallback,
            )

        if route == "SEARCH" and self.search_provider is not None:
            search_query = await rewrite_query(
                stripped,
                self.conversation.recent_messages(4),
                self.backend,
            )
            yield ChatEvent(
                type="status",
                data={
                    "phase": "searching",
                    "query": search_query,
                    "message": f"Searching the web: {search_query}",
                },
            )

            try:
                cached = self.cache.get(search_query, self.config.search.max_results)
                if cached is not None:
                    results = cached
                else:
                    results = await self.search_provider.search(
                        search_query,
                        n=self.config.search.max_results,
                    )
                    if results:
                        self.cache.set(search_query, self.config.search.max_results, results)
            except (SearchError, Exception) as exc:
                self.logger.error("Web search failed (%s): %s", type(exc).__name__, exc)
                async for event in self._stream_fallback_answer(
                    stripped,
                    reason="Web search failed.",
                    error_detail=f"{type(exc).__name__}: {exc}",
                ):
                    yield event
                return

            if not results:
                async for event in self._stream_fallback_answer(
                    stripped,
                    reason=f"No web results found for '{search_query}'.",
                ):
                    yield event
                return

            pages = await self.fetcher(
                results,
                timeout=self.config.search.timeout,
                max_bytes=self.config.search.max_page_bytes,
                max_chars=self.config.search.page_chars,
            )
            grounded_messages = build_grounded_messages(
                stripped,
                pages,
                self.conversation.get_messages(),
            )
            async for event in self._stream_answer(
                grounded_messages,
                stripped,
                sources=pages,
            ):
                yield event
            return

        # Standard conversational CHAT turn
        chat_messages = [*self.conversation.get_messages(), ChatMessage(role="user", content=stripped)]
        async for event in self._stream_answer(chat_messages, stripped):
            yield event

    async def extract_session_memories(self) -> int:
        """Run single exit extraction call and store up to 5 durable facts."""
        if self.memory_manager is None:
            return 0
        return await self.memory_manager.extract_and_store(
            self.conversation.get_messages(),
            self.backend,
            started_at=self._session_started_at,
        )
