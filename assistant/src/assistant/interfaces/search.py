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


class SearchProvider(ABC):
    """Abstract interface for search provider plugins."""

    @abstractmethod
    async def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        """Run an asynchronous search query and return normalized results."""
        ...
