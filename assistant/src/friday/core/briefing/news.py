"""Headlines fetcher using SearchProvider (`ddgs.news`) with 30-minute caching & offline fallback."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from friday.core.briefing.cache import BriefingCache
from friday.interfaces.search import SearchProvider, SearchResult


@dataclass(frozen=True, slots=True)
class HeadlineItem:
    """Single compact news headline (title, publisher source, URL, topic)."""

    title: str
    source: str
    url: str
    topic: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> HeadlineItem:
        return cls(
            title=str(raw.get("title") or "").strip(),
            source=str(raw.get("source") or "").strip(),
            url=str(raw.get("url") or "").strip(),
            topic=str(raw.get("topic") or "").strip(),
        )


def _extract_source_name(result: SearchResult) -> str:
    snippet = result.snippet.strip()
    if snippet and len(snippet) <= 40 and " " not in snippet.replace(" ", ""):
        return snippet
    if snippet and len(snippet) <= 36 and not snippet.endswith("."):
        return snippet
    if result.url:
        host = urlparse(result.url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        if host:
            return host
    return "News"


async def fetch_headlines(
    search_provider: SearchProvider | None,
    topics: Sequence[str],
    *,
    max_items: int = 5,
    cache: BriefingCache | None = None,
    force_refresh: bool = False,
    timeout: float = 6.0,
) -> tuple[list[HeadlineItem], bool, str]:
    """Fetch up to ``max_items`` news headlines with 30-min cache and offline fallback.

    Returns ``(items, offline_stale, fetched_at)``.
    """
    clean_topics = [" ".join(t.strip().split()) for t in topics if t and t.strip()]
    if not clean_topics:
        clean_topics = ["world"]
    cache_key = f"news:{','.join(t.lower() for t in clean_topics)}:{max_items}"

    if cache is not None and not force_refresh:
        hit = cache.get_section(cache_key, allow_stale=False)
        if hit is not None and isinstance(hit.value, list):
            items = [HeadlineItem.from_dict(x) for x in hit.value if isinstance(x, dict)]
            return items[:max_items], False, hit.cached_at_iso

    if search_provider is None:
        if cache is not None:
            stale = cache.get_section(cache_key, allow_stale=True)
            if stale is not None and isinstance(stale.value, list):
                items = [HeadlineItem.from_dict(x) for x in stale.value if isinstance(x, dict)]
                return items[:max_items], True, stale.cached_at_iso
        return [], False, ""

    per_topic = max(2, min(5, max_items))
    search_news_fn = getattr(search_provider, "search_news", None)

    async def _query_topic(topic: str) -> list[HeadlineItem]:
        if callable(search_news_fn):
            raw_list = await asyncio.wait_for(search_news_fn(topic, n=per_topic), timeout=timeout)
        else:
            raw_list = await asyncio.wait_for(
                search_provider.search(f"{topic} news", n=per_topic),
                timeout=timeout,
            )
        return [
            HeadlineItem(
                title=r.title.strip(),
                source=_extract_source_name(r),
                url=r.url.strip(),
                topic=topic,
            )
            for r in raw_list
            if r.title.strip()
        ]

    try:
        batches = await asyncio.gather(
            *(_query_topic(t) for t in clean_topics[:3]),
            return_exceptions=True,
        )
        merged: list[HeadlineItem] = []
        seen_keys: set[str] = set()
        first_error: Exception | None = None
        for batch in batches:
            if isinstance(batch, Exception):
                if first_error is None:
                    first_error = batch
                continue
            for item in batch:
                dedup_key = (item.url or item.title).lower()
                if dedup_key not in seen_keys:
                    seen_keys.add(dedup_key)
                    merged.append(item)
                    if len(merged) >= max_items:
                        break
            if len(merged) >= max_items:
                break

        if not merged and first_error is not None:
            raise first_error

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        if cache is not None and merged:
            now_str = cache.set_section(cache_key, [item.to_dict() for item in merged])
        return merged, False, now_str
    except Exception:
        if cache is not None:
            stale = cache.get_section(cache_key, allow_stale=True)
            if stale is not None and isinstance(stale.value, list):
                items = [HeadlineItem.from_dict(x) for x in stale.value if isinstance(x, dict)]
                return items[:max_items], True, stale.cached_at_iso
        raise
