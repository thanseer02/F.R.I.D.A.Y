"""Unit tests for DDGSearchProvider retry and error logging."""

from __future__ import annotations

import asyncio
import logging

import pytest

from friday.interfaces.search import SearchError, SearchResult
from friday.plugins.search.ddg_provider import DDGSearchProvider


class RatelimitException(RuntimeError):
    """Simulated ddgs rate-limit error."""


@pytest.mark.asyncio
async def test_ddg_retries_once_after_one_second_on_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleep_calls: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    attempts = 0
    provider = DDGSearchProvider(max_results=3, retry_delay=1.0)

    def fake_sync(query: str, limit: int) -> list[SearchResult]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RatelimitException("429 Too Many Requests")
        return [SearchResult(title="OK", url="https://example.com", snippet="Recovered")]

    monkeypatch.setattr(provider, "_search_sync", fake_sync)

    results = await provider.search("latest news", n=3)
    assert attempts == 2
    assert sleep_calls == [1.0]
    assert len(results) == 1
    assert results[0].title == "OK"


@pytest.mark.asyncio
async def test_ddg_logs_real_exception_at_error_level_after_retry_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def fake_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    logger = logging.getLogger("friday.test_ddg")
    provider = DDGSearchProvider(max_results=3, retry_delay=1.0, logger=logger)

    def always_timeout(query: str, limit: int) -> list[SearchResult]:
        raise TimeoutError("upstream read timed out")

    monkeypatch.setattr(provider, "_search_sync", always_timeout)

    with caplog.at_level(logging.ERROR, logger="friday.test_ddg"):
        with pytest.raises(SearchError, match="TimeoutError: upstream read timed out"):
            await provider.search("weather today", n=3)

    error_records = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(error_records) == 1
    assert "TimeoutError" in error_records[0].message
    assert "upstream read timed out" in error_records[0].message
