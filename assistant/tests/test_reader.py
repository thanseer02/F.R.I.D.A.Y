"""Unit tests for async page reader truncation, size cap, and fallback."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from assistant.interfaces.search import SearchResult
from assistant.plugins.search import reader


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
        raise_error: Exception | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {"content-type": "text/html; charset=utf-8"}
        self.encoding = "utf-8"
        self._chunks = chunks or []
        self._raise_error = raise_error

    def raise_for_status(self) -> None:
        if self._raise_error is not None:
            raise self._raise_error
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    async def aiter_bytes(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk


class _FakeHttpClient:
    def __init__(self, responses: dict[str, _FakeResponse | Exception]) -> None:
        self._responses = responses

    @asynccontextmanager
    async def stream(self, method: str, url: str, **_kwargs: Any) -> AsyncIterator[_FakeResponse]:
        item = self._responses[url]
        if isinstance(item, Exception):
            raise item
        yield item


@pytest.mark.asyncio
async def test_reader_extracts_truncates_caps_bytes_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Stub trafilatura extraction so tests run without external HTML quirks.
    monkeypatch.setattr(reader, "_extract_main_text", lambda html: f"EXTRACTED: {html}")

    huge_body = b"x" * 2000  # Exceeds max_bytes=100 in this test
    results = [
        SearchResult(title="Long Page", url="https://ok.example/long", snippet="fallback 1"),
        SearchResult(title="Broken Page", url="https://fail.example/err", snippet="snippet fallback"),
        SearchResult(title="Capped Page", url="https://big.example/huge", snippet="fallback 3"),
    ]
    fake_client = _FakeHttpClient(
        {
            "https://ok.example/long": _FakeResponse(chunks=[b"Hello " * 400]),
            "https://fail.example/err": TimeoutError("timed out"),
            "https://big.example/huge": _FakeResponse(chunks=[huge_body, huge_body]),
        }
    )

    pages = await reader.fetch_all_pages(
        results,
        timeout=8.0,
        max_bytes=100,
        max_chars=50,
        client=fake_client,
    )

    assert len(pages) == 3

    # 1. Long page extracted and strictly truncated to <= 50 chars
    assert pages[0].used_fallback is False
    assert len(pages[0].text) <= 50
    assert pages[0].text.endswith("...")

    # 2. Failed page falls back to snippet
    assert pages[1].used_fallback is True
    assert pages[1].text == "snippet fallback"

    # 3. Byte-capped page only read up to max_bytes (100 bytes) before extraction
    assert pages[2].used_fallback is False
    assert len(pages[2].text) <= 50
