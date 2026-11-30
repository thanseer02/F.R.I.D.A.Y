"""API and security tests for the Friday local FastAPI UI server."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
import json

from fastapi.testclient import TestClient

from friday.core.config import AssistantConfig
from friday.core.stats import OllamaModelStatus, ProcessStats, ResourceStats
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.search import PageContent, SearchProvider, SearchResult
from friday.ui.server import create_ui_app


class FakeUIBackend(LLMBackend):
    def __init__(self, delay: float = 0.0) -> None:
        self._delay = delay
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
            yield "latest Python 3.13 news"
            return
        for chunk in ("Hello ", "from ", "Friday [1]."):
            if self._delay > 0:
                await asyncio.sleep(self._delay)
            yield chunk

    async def unload(self) -> None:
        self.unloaded = True


class FakeUISearch(SearchProvider):
    async def search(self, query: str, n: int = 3) -> list[SearchResult]:
        return [
            SearchResult(
                title="Example News",
                url="https://example.com/news",
                snippet="Python news snippet.",
            )
        ]


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_type = ""
        data = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_type = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if ev_type and data:
            events.append((ev_type, json.loads(data)))
    return events


def test_ui_token_auth_and_status_endpoint() -> None:
    async def fake_stats(_host: str) -> ResourceStats:
        return ResourceStats(
            process=ProcessStats(ram_mb=41.2, cpu_percent=0.5, threads=4),
            ollama_reachable=True,
            ollama_models=[
                OllamaModelStatus(name="llama3.2:3b", ram_mb=2048.0, expires_in_seconds=95.0)
            ],
        )

    app = create_ui_app(
        backend=FakeUIBackend(),
        config=AssistantConfig(),
        port=8123,
        auth_token="secret-test-token",
        stats_collector=fake_stats,
    )
    with TestClient(app) as client:
        # Page & static assets load
        page = client.get("/")
        assert page.status_code == 200
        assert "Friday" in page.text

        # Missing or wrong token is rejected on API calls
        assert client.get("/api/status").status_code == 401
        assert client.get("/api/status", headers={"X-Friday-Token": "wrong"}).status_code == 401
        assert client.post("/api/new", json={"session_id": "t1"}).status_code == 401

        # Valid token succeeds
        ok = client.get("/api/status", headers={"X-Friday-Token": "secret-test-token"})
        assert ok.status_code == 200
        body = ok.json()
        assert body["model"] == "llama3.2:3b"
        assert body["ollama_reachable"] is True
        assert body["friday_ram_mb"] == 41.2
        assert body["loaded_model"] == "llama3.2:3b"


def test_ui_chat_sse_stream_search_sources_new_and_stop() -> None:
    async def fake_fetcher(results: Sequence[SearchResult], **_kwargs: object) -> list[PageContent]:
        return [PageContent(title=r.title, url=r.url, text="Extracted news body.") for r in results]

    app = create_ui_app(
        backend=FakeUIBackend(),
        search_provider=FakeUISearch(),
        config=AssistantConfig(),
        port=8123,
        auth_token="secret-test-token",
        page_fetcher=fake_fetcher,
    )
    headers = {"X-Friday-Token": "secret-test-token"}

    with TestClient(app) as client:
        resp = client.post(
            "/api/chat",
            headers=headers,
            json={"message": "latest news about Python", "session_id": "tab-1"},
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        types = [t for t, _ in events]
        assert "status" in types
        assert "token" in types
        assert "sources" in types
        assert types[-1] == "done"

        sources_payload = next(d for t, d in events if t == "sources")
        assert sources_payload["items"][0]["url"] == "https://example.com/news"

        # Stop when idle returns stopped=False cleanly
        stop_resp = client.post("/api/stop", headers=headers, json={"session_id": "tab-1"})
        assert stop_resp.status_code == 200
        assert stop_resp.json() == {"stopped": False}

        # New chat clears session history
        new_resp = client.post("/api/new", headers=headers, json={"session_id": "tab-1"})
        assert new_resp.status_code == 200
        assert new_resp.json() == {"cleared": True}

        # web_search=False skips search even for time-sensitive queries, and accepts restored history
        no_search_resp = client.post(
            "/api/chat",
            headers=headers,
            json={
                "message": "latest news today",
                "session_id": "tab-restored",
                "web_search": False,
                "history": [
                    {"role": "user", "content": "hi"},
                    {"role": "assistant", "content": "hello!"},
                ],
            },
        )
        assert no_search_resp.status_code == 200
        no_search_events = _parse_sse(no_search_resp.text)
        no_search_types = [t for t, _ in no_search_events]
        assert "sources" not in no_search_types
        assert no_search_types[-1] == "done"
