"""In-memory LRU cache with TTL expiration for web search results."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
import time

from assistant.interfaces.search import SearchResult


class SearchCache:
    """Small bounded LRU cache storing search results with a TTL in seconds."""

    def __init__(
        self,
        *,
        max_size: int = 64,
        ttl_seconds: float = 600.0,
        time_fn: Callable[[], float] | None = None,
    ) -> None:
        if max_size <= 0:
            raise ValueError("max_size must be > 0.")
        self._max_size = max_size
        self._ttl_seconds = max(0.0, float(ttl_seconds))
        self._time = time_fn or time.monotonic
        self._store: OrderedDict[tuple[str, int], tuple[float, list[SearchResult]]] = OrderedDict()

    @staticmethod
    def _normalize_key(query: str, n: int) -> tuple[str, int]:
        return (" ".join(query.strip().lower().split()), n)

    def get(self, query: str, n: int) -> list[SearchResult] | None:
        """Return cached results if present and unexpired, else None."""
        if self._ttl_seconds <= 0.0:
            return None
        key = self._normalize_key(query, n)
        entry = self._store.get(key)
        if entry is None:
            return None
        inserted_at, results = entry
        if (self._time() - inserted_at) > self._ttl_seconds:
            del self._store[key]
            return None
        self._store.move_to_end(key)
        return list(results)

    def set(self, query: str, n: int, results: list[SearchResult]) -> None:
        """Insert or refresh results in the LRU cache."""
        if self._ttl_seconds <= 0.0:
            return
        key = self._normalize_key(query, n)
        self._store[key] = (self._time(), list(results))
        self._store.move_to_end(key)
        while len(self._store) > self._max_size:
            self._store.popitem(last=False)

    def __len__(self) -> int:
        return len(self._store)
