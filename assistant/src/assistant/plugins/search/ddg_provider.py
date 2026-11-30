"""DuckDuckGo search provider using the `ddgs` package (lazy-imported)."""

from __future__ import annotations

import asyncio
from typing import Any

from assistant.interfaces.search import SearchError, SearchProvider, SearchResult


class DDGSearchProvider(SearchProvider):
    """SearchProvider implementation backed by DuckDuckGo via `ddgs`."""

    def __init__(self, max_results: int = 3) -> None:
        self._max_results = max(1, max_results)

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
        """Search DuckDuckGo asynchronously without blocking the event loop."""
        limit = max(1, min(n, self._max_results))
        try:
            return await asyncio.to_thread(self._search_sync, query, limit)
        except Exception as exc:
            raise SearchError(f"DuckDuckGo search failed: {exc}") from exc


def create_ddg_provider(**kwargs: Any) -> DDGSearchProvider:
    """Factory entry point referenced by TOML search configuration."""
    return DDGSearchProvider(**kwargs)
