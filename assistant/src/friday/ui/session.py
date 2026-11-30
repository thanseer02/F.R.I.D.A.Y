"""Per-tab chat session management wrapping core ChatEngine."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
import contextlib
import logging

from friday.core.cache import SearchCache
from friday.core.chat_engine import ChatEngine, ChatEvent, PageFetcher
from friday.core.config import AssistantConfig
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import SearchProvider


class ChatSession:
    """Single browser-tab session wrapping ChatEngine with cancellation support."""

    def __init__(self, session_id: str, engine: ChatEngine) -> None:
        self.session_id = session_id
        self.engine = engine
        self._cancel_event: asyncio.Event | None = None

    @property
    def is_generating(self) -> bool:
        """Return True while a response stream is currently active."""
        return self._cancel_event is not None and not self._cancel_event.is_set()

    async def stop(self) -> bool:
        """Cancel the currently streaming turn if active."""
        if self._cancel_event is None or self._cancel_event.is_set():
            return False
        self._cancel_event.set()
        return True

    async def reset(self) -> None:
        """Stop any active turn and clear conversation history."""
        await self.stop()
        self.engine.clear()

    async def stream_turn(
        self,
        message: str,
        *,
        web_search: bool = True,
        history: Sequence[ChatMessage] | None = None,
    ) -> AsyncIterator[ChatEvent]:
        """Stream ChatEvents for one user message, supporting immediate cancellation."""
        if self._cancel_event is not None:
            await self.stop()

        if history is not None:
            self.engine.load_history(history)

        cancel_event = asyncio.Event()
        self._cancel_event = cancel_event
        gen = self.engine.send_message(message, web_search=web_search)
        cancel_wait = asyncio.create_task(cancel_event.wait())

        try:
            while True:
                next_task = asyncio.create_task(gen.__anext__())
                done, _ = await asyncio.wait(
                    {next_task, cancel_wait},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if cancel_wait in done:
                    next_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
                        await next_task
                    yield ChatEvent(type="done", data={"reply": "", "cancelled": True})
                    return

                try:
                    event = next_task.result()
                except StopAsyncIteration:
                    return
                yield event
        finally:
            cancel_wait.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cancel_wait
            with contextlib.suppress(Exception):
                await gen.aclose()
            if self._cancel_event is cancel_event:
                self._cancel_event = None


class SessionManager:
    """Creates and tracks per-tab ChatSession instances lazily."""

    def __init__(
        self,
        backend: LLMBackend,
        *,
        search_provider: SearchProvider | None = None,
        config: AssistantConfig | None = None,
        page_fetcher: PageFetcher | None = None,
        logger: logging.Logger | None = None,
        on_activity: Callable[[], None] | None = None,
    ) -> None:
        self._backend = backend
        self._search_provider = search_provider
        self._config = config or AssistantConfig()
        self._page_fetcher = page_fetcher
        self._logger = logger or logging.getLogger("friday.ui")
        self._on_activity = on_activity
        self._shared_cache = SearchCache(ttl_seconds=float(self._config.search.cache_ttl))
        self._sessions: dict[str, ChatSession] = {}

    def touch_activity(self) -> None:
        """Notify lifecycle activity callback if provided."""
        if self._on_activity is not None:
            self._on_activity()

    def get_or_create(self, session_id: str) -> ChatSession:
        """Return an existing ChatSession for ``session_id`` or create a new one."""
        clean_id = session_id.strip() or "default"
        existing = self._sessions.get(clean_id)
        if existing is not None:
            return existing
        engine = ChatEngine(
            self._backend,
            search_provider=self._search_provider,
            config=self._config,
            cache=self._shared_cache,
            page_fetcher=self._page_fetcher,
            logger=self._logger,
        )
        session = ChatSession(clean_id, engine)
        self._sessions[clean_id] = session
        return session

    def get(self, session_id: str) -> ChatSession | None:
        """Return an existing ChatSession or None."""
        clean_id = session_id.strip() or "default"
        return self._sessions.get(clean_id)

    async def close_all(self) -> None:
        """Stop all active streams and clear session references."""
        for session in list(self._sessions.values()):
            await session.stop()
        self._sessions.clear()
