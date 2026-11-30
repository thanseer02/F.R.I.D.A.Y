"""Unit tests for the LRU + TTL search cache."""

from __future__ import annotations

from assistant.core.cache import SearchCache
from assistant.interfaces.search import SearchResult


def test_cache_ttl_expiration_and_lru_eviction() -> None:
    now = 100.0

    def fake_clock() -> float:
        return now

    cache = SearchCache(max_size=2, ttl_seconds=600.0, time_fn=fake_clock)
    r1 = [SearchResult(title="One", url="https://1.example", snippet="s1")]
    r2 = [SearchResult(title="Two", url="https://2.example", snippet="s2")]
    r3 = [SearchResult(title="Three", url="https://3.example", snippet="s3")]

    cache.set("First Query", 3, r1)
    cache.set("Second Query", 3, r2)

    # Normalized lookup refreshes LRU recency of "First Query"
    assert cache.get("  first query ", 3) == r1

    # Adding a 3rd entry evicts "Second Query" (least recently used)
    cache.set("Third Query", 3, r3)
    assert cache.get("Second Query", 3) is None
    assert cache.get("First Query", 3) == r1
    assert cache.get("Third Query", 3) == r3

    # Advance past 10-minute (600s) TTL -> entries expire
    now += 601.0
    assert cache.get("First Query", 3) is None
    assert cache.get("Third Query", 3) is None
