"""DuckDuckGo search provider using `ddgs` with rate-limit/timeout retry and error logging."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from friday.interfaces.search import SearchError, SearchProvider, SearchResult


def _is_retryable_search_error(exc: Exception) -> bool:
    """Return True for ddgs rate-limit or timeout errors."""
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if isinstance(exc, TimeoutError):
        return True
    if "ratelimit" in name or "rate limit" in msg or "ratelimit" in msg:
        return True
    if "timeout" in name or "timed out" in msg or "timeout" in msg:
        return True
    return False


class DDGSearchProvider(SearchProvider):
    """SearchProvider implementation backed by DuckDuckGo via `ddgs`."""

    def __init__(
        self,
        max_results: int = 3,
        *,
        retry_delay: float = 1.0,
        logger: logging.Logger | None = None,
    ) -> None:
        self._max_results = max(1, max_results)
        self._retry_delay = max(0.0, retry_delay)
        self._logger = logger or logging.getLogger("friday.search.ddg")

    def _search_sync(self, query: str, limit: int) -> list[SearchResult]:
        from ddgs import DDGS

        raw_results = DDGS().text(query, max_results=limit)
        results: list[SearchResult] = []
        for item in raw_results or ():
            title = str(item.get("title") or "").strip()
            url = str(item.get("href") or item.get("url") or "").strip()
            snippet = str(item.get("body") or item.get("snippet") or "").strip()
            if url:
                results.append(
                    SearchResult(
                        title=title or url,
                        url=url,
                        snippet=snippet,
                    )
                )
        return results

    async def search(self, query: str, n: int = 3) -> list[SearchResult]:
        """Search DuckDuckGo asynchronously, retrying once after 1s on rate-limit/timeout."""
        limit = max(1, min(n, self._max_results))
        last_exc: Exception | None = None

        for attempt in range(2):
            try:
                return await asyncio.to_thread(self._search_sync, query, limit)
            except Exception as exc:
                last_exc = exc
                if attempt == 0 and _is_retryable_search_error(exc):
                    self._logger.warning(
                        "DuckDuckGo search hit %s (%s); retrying in %.1fs.",
                        type(exc).__name__,
                        exc,
                        self._retry_delay,
                    )
                    await asyncio.sleep(self._retry_delay)
                    continue
                self._logger.error(
                    "DuckDuckGo search failed (%s): %s",
                    type(exc).__name__,
                    exc,
                )
                raise SearchError(f"{type(exc).__name__}: {exc}") from exc

        assert last_exc is not None
        raise SearchError(f"{type(last_exc).__name__}: {last_exc}") from last_exc

    def _news_sync(self, query: str, limit: int) -> list[SearchResult]:
        from ddgs import DDGS

        raw_results = DDGS().news(query, max_results=limit)
        results: list[SearchResult] = []
        for item in raw_results or ():
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or item.get("href") or "").strip()
            source = str(item.get("source") or "").strip()
            if url or title:
                results.append(
                    SearchResult(
                        title=title or url,
                        url=url,
                        snippet=source,
                    )
                )
        return results

    async def search_news(self, query: str, n: int = 5) -> list[SearchResult]:
        """Fetch top news headlines asynchronously using `DDGS().news`."""
        limit = max(1, min(n, 10))
        try:
            return await asyncio.to_thread(self._news_sync, query, limit)
        except Exception as exc:
            self._logger.error(
                "DuckDuckGo news failed (%s): %s",
                type(exc).__name__,
                exc,
            )
            raise SearchError(f"{type(exc).__name__}: {exc}") from exc


def create_ddg_provider(**kwargs: Any) -> DDGSearchProvider:
    """Factory entry point referenced by TOML search configuration."""
    return DDGSearchProvider(**kwargs)
