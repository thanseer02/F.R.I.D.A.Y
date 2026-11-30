"""Unit tests for per-tab ChatSession and SessionManager."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

import pytest

from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.ui.session import SessionManager


class SlowFakeBackend(LLMBackend):
    """Fake backend emitting chunks with an async pause to test cancellation."""

    def __init__(self) -> None:
        self.unloaded = False

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        for chunk in ("one ", "two ", "three ", "four"):
            await asyncio.sleep(0.05)
            yield chunk

    async def unload(self) -> None:
        self.unloaded = True


@pytest.mark.asyncio
async def test_session_isolation_reset_and_stop_cancellation() -> None:
    backend = SlowFakeBackend()
    manager = SessionManager(backend, config=AssistantConfig())

    tab_a = manager.get_or_create("tab-a")
    tab_b = manager.get_or_create("tab-b")
    assert tab_a is not tab_b
    assert manager.get_or_create("tab-a") is tab_a

    # Complete a turn on tab A
    events_a = [ev async for ev in tab_a.stream_turn("hello")]
    assert any(ev.type == "token" for ev in events_a)
    assert events_a[-1].type == "done"
    assert len(tab_a.engine.get_history()) == 3
    assert len(tab_b.engine.get_history()) == 1

    # Reset tab A clears only tab A
    await tab_a.reset()
    assert len(tab_a.engine.get_history()) == 1

    # Start streaming on tab B and stop mid-generation
    collected = []

    async def consume_and_stop() -> None:
        async for ev in tab_b.stream_turn("hi"):
            collected.append(ev)
            if ev.type == "token":
                await tab_b.stop()

    await consume_and_stop()
    assert collected[-1].type == "done"
    assert collected[-1].data.get("cancelled") is True
    # Cancelled turn does not commit partial history
    assert len(tab_b.engine.get_history()) == 1
