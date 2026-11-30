"""Unit tests for the streaming chat loop using a FakeBackend."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import pytest

from assistant.cli.main import run_chat_loop
from assistant.core.config import AssistantConfig
from assistant.core.events import Event, EventBus
from assistant.core.lifecycle import AppLifecycle
from assistant.interfaces.llm import ChatMessage, LLMBackend
from assistant.platform.paths import AppPaths


class FakeBackend(LLMBackend):
    """In-memory deterministic LLMBackend for testing the chat loop."""

    def __init__(self, reply_chunks: tuple[str, ...] = ("Hello ", "from ", "fake!")) -> None:
        self._reply_chunks = reply_chunks
        self.calls: list[tuple[list[ChatMessage], bool]] = []
        self.unloaded = False

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
    ) -> AsyncIterator[str]:
        self.calls.append((list(messages), stream))
        for chunk in self._reply_chunks:
            yield chunk

    async def unload(self) -> None:
        self.unloaded = True


@pytest.mark.asyncio
async def test_chat_loop_streams_and_unloads_with_fake_backend() -> None:
    backend = FakeBackend(("Hi ", "there!"))
    prompts = iter(["Hello assistant", "exit"])
    outputs: list[str] = []

    async def fake_input(_prompt: str) -> str:
        return next(prompts)

    def fake_output(text: str, newline: bool = False) -> None:
        outputs.append(text + ("\n" if newline else ""))

    history = await run_chat_loop(
        backend,
        read_input=fake_input,
        write_output=fake_output,
    )

    assert len(backend.calls) == 1
    sent_messages, used_stream = backend.calls[0]
    assert used_stream is True
    assert sent_messages[0] == ChatMessage(role="user", content="Hello assistant")
    assert history == [
        ChatMessage(role="user", content="Hello assistant"),
        ChatMessage(role="assistant", content="Hi there!"),
    ]
    assert "Hi there!\n" in "".join(outputs)
    assert backend.unloaded is True


@pytest.mark.asyncio
async def test_lifecycle_resolves_fake_backend_and_emits_events(tmp_path) -> None:
    config = AssistantConfig.model_validate(
        {"app": {"name": "assistant", "log_level": "INFO"}, "plugins": {"llm": {"active": "fake"}}}
    )
    paths = AppPaths(
        config_dir=tmp_path / "cfg",
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        log_dir=tmp_path / "logs",
    )
    bus = EventBus()
    seen_events: list[str] = []

    async def record_event(event: Event) -> None:
        seen_events.append(event.name)

    bus.subscribe("app.started", record_event)
    bus.subscribe("app.stopped", record_event)

    lifecycle = AppLifecycle(config, paths=paths, events=bus)
    fake_backend = FakeBackend()
    lifecycle.registry.register_plugin("llm", "fake", lambda: fake_backend)

    await lifecycle.startup()
    active = lifecycle.get_active_llm()
    assert active is fake_backend
    await lifecycle.shutdown()

    assert fake_backend.unloaded is True
    assert seen_events == ["app.started", "app.stopped"]
