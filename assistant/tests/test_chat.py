"""Unit and integration tests for the streaming chat loop with FakeBackend & FakeSearchProvider."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import pytest

from friday.cli.main import run_chat_loop
from friday.core.config import AssistantConfig, PersonaSection, build_system_prompt
from friday.core.events import Event, EventBus
from friday.core.lifecycle import AppLifecycle
from friday.core.stats import OllamaModelStatus, ProcessStats, ResourceStats
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import PageContent, SearchError, SearchProvider, SearchResult
from friday.platform.paths import AppPaths


class FakeBackend(LLMBackend):
    """In-memory deterministic LLMBackend for testing chat, rewriting, and grounding."""

    def __init__(self, reply_chunks: tuple[str, ...] = ("Hello ", "from ", "fake!")) -> None:
        self._reply_chunks = reply_chunks
        self.calls: list[tuple[list[ChatMessage], bool]] = []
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
        self.calls.append((list(messages), stream))
        if not stream:
            yield "latest Python 3.13 release features"
            return
        for chunk in self._reply_chunks:
            yield chunk

    async def unload(self) -> None:
        self.unloaded = True


class FakeSearchProvider(SearchProvider):
    """Deterministic SearchProvider stub."""

    def __init__(
        self,
        results: list[SearchResult] | None = None,
        *,
        fail: bool = False,
    ) -> None:
        self._results = results if results is not None else []
        self._fail = fail
        self.queries: list[tuple[str, int]] = []

    async def search(self, query: str, n: int = 3) -> list[SearchResult]:
        self.queries.append((query, n))
        if self._fail:
            raise SearchError("Simulated offline search failure")
        return self._results[:n]


@pytest.mark.asyncio
async def test_chat_loop_streams_and_unloads_with_fake_backend() -> None:
    backend = FakeBackend(("Hi ", "there!"))
    prompts = iter(["Explain asyncio", "exit"])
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
    assert sent_messages[0].role == "system"
    assert sent_messages[0].content.startswith(build_system_prompt("Friday"))
    assert sent_messages[1] == ChatMessage(role="user", content="Explain asyncio")
    assert history == [
        ChatMessage(role="system", content=build_system_prompt("Friday")),
        ChatMessage(role="user", content="Explain asyncio"),
        ChatMessage(role="assistant", content="Hi there!"),
    ]
    rendered = "".join(outputs)
    assert "Friday: Hi there!\n" in rendered
    assert backend.unloaded is True


@pytest.mark.asyncio
async def test_persona_name_from_config_appears_in_system_prompt() -> None:
    backend = FakeBackend(("Ready.",))
    prompts = iter(["explain gravity", "exit"])
    outputs: list[str] = []
    cfg = AssistantConfig(persona=PersonaSection(name="Friday-Test"))

    async def fake_input(_prompt: str) -> str:
        return next(prompts)

    def fake_output(text: str, newline: bool = False) -> None:
        outputs.append(text + ("\n" if newline else ""))

    await run_chat_loop(
        backend,
        read_input=fake_input,
        write_output=fake_output,
        config=cfg,
    )

    sent_messages, _ = backend.calls[0]
    assert sent_messages[0].role == "system"
    assert "Friday-Test" in sent_messages[0].content
    assert "Friday-Test: Ready.\n" in "".join(outputs)


@pytest.mark.asyncio
async def test_chat_loop_integration_with_search_grounding_and_clean_history() -> None:
    backend = FakeBackend(("Python 3.13 ", "added free-threading [1]."))
    search = FakeSearchProvider(
        [
            SearchResult(
                title="Python 3.13 Docs",
                url="https://docs.python.org/3.13/",
                snippet="Free-threaded CPython.",
            )
        ]
    )
    prompts = iter(["explain python decorators", "what is the latest Python release?", "exit"])
    outputs: list[str] = []

    async def fake_input(_prompt: str) -> str:
        return next(prompts)

    def fake_output(text: str, newline: bool = False) -> None:
        outputs.append(text + ("\n" if newline else ""))

    async def fake_fetcher(results: Sequence[SearchResult], **_kwargs: object) -> list[PageContent]:
        return [
            PageContent(
                title=r.title,
                url=r.url,
                text="Extracted page text: free-threaded mode [PEP 703].",
            )
            for r in results
        ]

    history = await run_chat_loop(
        backend,
        read_input=fake_input,
        write_output=fake_output,
        search_provider=search,
        config=AssistantConfig(),
        page_fetcher=fake_fetcher,
    )

    rendered = "".join(outputs)
    assert "(searching: latest Python 3.13 release features)" in rendered
    assert "Friday: Python 3.13 added free-threading [1].\n" in rendered
    assert "Sources:\n[1] Python 3.13 Docs - https://docs.python.org/3.13/" in rendered

    # History contains ONLY system prompt + plain user questions and answers (never search dump).
    assert history == [
        ChatMessage(role="system", content=build_system_prompt("Friday")),
        ChatMessage(role="user", content="explain python decorators"),
        ChatMessage(role="assistant", content="Python 3.13 added free-threading [1]."),
        ChatMessage(role="user", content="what is the latest Python release?"),
        ChatMessage(role="assistant", content="Python 3.13 added free-threading [1]."),
    ]
    assert all("Extracted page text" not in m.content for m in history)
    assert backend.unloaded is True


@pytest.mark.asyncio
async def test_chat_loop_handles_search_failure_gracefully(caplog: pytest.LogCaptureFixture) -> None:
    backend = FakeBackend(("Fallback ", "answer from local model."))
    failing_search = FakeSearchProvider(fail=True)
    prompts = iter(["latest news today", "exit"])
    outputs: list[str] = []

    async def fake_input(_prompt: str) -> str:
        return next(prompts)

    def fake_output(text: str, newline: bool = False) -> None:
        outputs.append(text + ("\n" if newline else ""))

    with caplog.at_level("ERROR", logger="friday"):
        history = await run_chat_loop(
            backend,
            read_input=fake_input,
            write_output=fake_output,
            search_provider=failing_search,
            config=AssistantConfig(),
            debug=False,
        )

    rendered = "".join(outputs)
    assert "Web search failed." in rendered
    assert "may be out of date" in rendered
    assert "Friday: Fallback answer from local model.\n" in rendered
    assert "[debug]" not in rendered
    assert any("SearchError" in rec.message for rec in caplog.records)
    assert history == [
        ChatMessage(role="system", content=build_system_prompt("Friday")),
        ChatMessage(role="user", content="latest news today"),
        ChatMessage(role="assistant", content="Fallback answer from local model."),
    ]
    assert backend.unloaded is True


@pytest.mark.asyncio
async def test_chat_loop_debug_flag_prints_search_exception_and_continues() -> None:
    backend = FakeBackend(("Local ", "reply."))
    failing_search = FakeSearchProvider(fail=True)
    prompts = iter(["weather today", "exit"])
    outputs: list[str] = []

    async def fake_input(_prompt: str) -> str:
        return next(prompts)

    def fake_output(text: str, newline: bool = False) -> None:
        outputs.append(text + ("\n" if newline else ""))

    await run_chat_loop(
        backend,
        read_input=fake_input,
        write_output=fake_output,
        search_provider=failing_search,
        config=AssistantConfig(),
        debug=True,
    )

    rendered = "".join(outputs)
    assert "[debug] SearchError: Simulated offline search failure" in rendered
    assert "[debug] time:" in rendered
    assert "tok/s | Friday RAM:" in rendered
    assert "Friday: Local reply.\n" in rendered


@pytest.mark.asyncio
async def test_chat_loop_stats_command_prints_once_without_touching_history() -> None:
    backend = FakeBackend(("Unused",))
    prompts = iter(["/stats", "exit"])
    outputs: list[str] = []

    async def fake_input(_prompt: str) -> str:
        return next(prompts)

    def fake_output(text: str, newline: bool = False) -> None:
        outputs.append(text + ("\n" if newline else ""))

    async def fake_collector(_host: str) -> ResourceStats:
        return ResourceStats(
            process=ProcessStats(ram_mb=42.5, cpu_percent=1.2, threads=5),
            ollama_reachable=True,
            ollama_models=[
                OllamaModelStatus(name="llama3.2:3b", ram_mb=2048.0, expires_in_seconds=90.0)
            ],
        )

    history = await run_chat_loop(
        backend,
        read_input=fake_input,
        write_output=fake_output,
        stats_collector=fake_collector,
    )

    rendered = "".join(outputs)
    assert "Friday process: RAM 42.5 MB | CPU 1.2% | Threads 5" in rendered
    assert "Ollama model: llama3.2:3b | RAM 2048.0 MB | Unload in 1m 30s" in rendered
    assert backend.calls == []
    assert history == [ChatMessage(role="system", content=build_system_prompt("Friday"))]


@pytest.mark.asyncio
async def test_lifecycle_resolves_fake_backend_and_emits_events(tmp_path) -> None:
    config = AssistantConfig.model_validate(
        {"app": {"name": "friday", "log_level": "INFO"}, "plugins": {"llm": {"active": "fake"}}}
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
