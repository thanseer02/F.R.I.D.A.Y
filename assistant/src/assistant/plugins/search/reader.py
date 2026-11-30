"""Async parallel web page fetcher and text extractor with strict limits."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from assistant.interfaces.search import PageContent, SearchResult

DEFAULT_USER_AGENT = "AssistantLocalBot/0.1 (+https://localhost)"


def _extract_main_text(html: str) -> str:
    """Extract clean article/body text using trafilatura (lazy-imported)."""
    import trafilatura

    extracted = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=False,
        no_fallback=False,
    )
    return (extracted or "").strip()


def _truncate(text: str, max_chars: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    if max_chars <= 3:
        return cleaned[:max_chars]
    return cleaned[: max_chars - 3].rstrip() + "..."


async def fetch_page_content(
    client: Any,
    result: SearchResult,
    *,
    timeout: float = 8.0,
    max_bytes: int = 1_048_576,
    max_chars: int = 1500,
) -> PageContent:
    """Fetch a single URL with strict timeout and byte cap, falling back to snippet."""
    fallback_text = _truncate(result.snippet, max_chars) if result.snippet else ""

    try:
        async with client.stream(
            "GET",
            result.url,
            follow_redirects=True,
            timeout=timeout,
        ) as response:
            response.raise_for_status()
            content_type = str(response.headers.get("content-type", "")).lower()
            if content_type and not (
                "text/" in content_type
                or "html" in content_type
                or "xml" in content_type
                or "json" in content_type
            ):
                return PageContent(
                    title=result.title,
                    url=result.url,
                    text=fallback_text,
                    used_fallback=True,
                )

            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                remaining = max_bytes - len(buffer)
                if remaining <= 0:
                    break
                buffer.extend(chunk[:remaining])
                if len(buffer) >= max_bytes:
                    break

            encoding = getattr(response, "encoding", None) or "utf-8"
            html = bytes(buffer).decode(encoding, errors="replace")

        extracted = await asyncio.to_thread(_extract_main_text, html)
        if extracted:
            return PageContent(
                title=result.title,
                url=result.url,
                text=_truncate(extracted, max_chars),
                used_fallback=False,
            )
    except Exception:
        pass

    return PageContent(
        title=result.title,
        url=result.url,
        text=fallback_text,
        used_fallback=True,
    )


async def fetch_all_pages(
    results: Sequence[SearchResult],
    *,
    timeout: float = 8.0,
    max_bytes: int = 1_048_576,
    max_chars: int = 1500,
    client: Any | None = None,
) -> list[PageContent]:
    """Fetch and extract all search results concurrently using asyncio.gather."""
    if not results:
        return []

    if client is not None:
        return list(
            await asyncio.gather(
                *(
                    fetch_page_content(
                        client,
                        item,
                        timeout=timeout,
                        max_bytes=max_bytes,
                        max_chars=max_chars,
                    )
                    for item in results
                )
            )
        )

    import httpx

    async with httpx.AsyncClient(
        timeout=timeout,
        headers={"User-Agent": DEFAULT_USER_AGENT},
    ) as managed_client:
        return list(
            await asyncio.gather(
                *(
                    fetch_page_content(
                        managed_client,
                        item,
                        timeout=timeout,
                        max_bytes=max_bytes,
                        max_chars=max_chars,
                    )
                    for item in results
                )
            )
        )
