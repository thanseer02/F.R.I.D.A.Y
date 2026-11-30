"""Abstract search provider interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SearchResult:
    """Normalized search result item."""

    title: str
    url: str
    snippet: str


@dataclass(frozen=True, slots=True)
class PageContent:
    """Extracted page text (or snippet fallback) used for grounded prompting."""

    title: str
    url: str
    text: str
    used_fallback: bool = False


class SearchError(RuntimeError):
    """Raised when a search provider fails (e.g. offline or upstream error)."""


class SearchProvider(ABC):
    """Abstract interface for search provider plugins."""

    @abstractmethod
    async def search(self, query: str, n: int = 3) -> list[SearchResult]:
        """Run an asynchronous search query and return up to ``n`` results."""
        ...
