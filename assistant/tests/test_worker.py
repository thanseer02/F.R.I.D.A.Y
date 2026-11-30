"""Unit tests for the Qt ChatWorker thread and asyncio signal bridge."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
import pytest

from friday.core.config import AssistantConfig
from friday.desktop.worker import ChatWorker
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import PageContent, SearchError, SearchProvider, SearchResult


class FakeWorkerBackend(LLMBackend):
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
        if not stream:
            yield "latest Python news"
            return
        for chunk in ("Hello ", "desktop ", "user!"):
            yield chunk

    async def unload(self) -> None:
        self.unloaded = True


class FakeWorkerSearch(SearchProvider):
    def __init__(self, fail: bool = False) -> None:
        self._fail = fail

    async def search(self, query: str, n: int = 3) -> list[SearchResult]:
        if self._fail:
            raise SearchError("offline")
        return [
            SearchResult(
                title="Python Org",
                url="https://python.org",
                snippet="Python news",
            )
        ]


def _wait_until(predicate, timeout_ms: int = 3000) -> None:
    app = QCoreApplication.instance() or QCoreApplication([])
    loop = QEventLoop()
    check_timer = QTimer()
    check_timer.setInterval(10)

    def _poll() -> None:
        if predicate():
            check_timer.stop()
            loop.quit()

    timeout_timer = QTimer()
    timeout_timer.setSingleShot(True)
    timeout_timer.timeout.connect(loop.quit)

    check_timer.timeout.connect(_poll)
    check_timer.start()
    timeout_timer.start(timeout_ms)
    if not predicate():
        loop.exec()
    check_timer.stop()
    timeout_timer.stop()
    app.processEvents()


def test_worker_emits_status_tokens_sources_and_done() -> None:
    _app = QCoreApplication.instance() or QCoreApplication([])
    backend = FakeWorkerBackend()
    search = FakeWorkerSearch()

    async def fake_fetcher(results: Sequence[SearchResult], **_kwargs: object) -> list[PageContent]:
        return [PageContent(title=r.title, url=r.url, text="Extracted body") for r in results]

    worker = ChatWorker(
        backend,
        search_provider=search,
        config=AssistantConfig(),
        page_fetcher=fake_fetcher,
    )

    statuses: list[dict] = []
    tokens: list[str] = []
    sources: list[list[dict]] = []
    done_events: list[dict] = []
    errors: list[str] = []

    worker.status_changed.connect(statuses.append)
    worker.token_received.connect(tokens.append)
    worker.sources_received.connect(sources.append)
    worker.turn_finished.connect(done_events.append)
    worker.error_occurred.connect(errors.append)

    worker.start()
    try:
        worker.send_message("latest news about Python")
        _wait_until(lambda: len(done_events) == 1)

        assert errors == []
        assert any(s.get("phase") == "searching" for s in statuses)
        assert "".join(tokens) == "Hello desktop user!"
        assert len(sources) == 1
        assert sources[0][0]["url"] == "https://python.org"
        assert done_events[0]["cancelled"] is False
    finally:
        worker.shutdown()

    assert backend.unloaded is True
