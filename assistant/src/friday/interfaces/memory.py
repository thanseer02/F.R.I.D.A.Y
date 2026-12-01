"""Abstract long-term memory storage interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    """Single stored durable fact or user preference."""

    id: int
    text: str
    category: str = "general"
    source: str = "extracted"
    created_at: str = ""
    last_used_at: str | None = None
    score: float = 1.0


class MemoryStore(ABC):
    """Abstract persistent local memory store."""

    @abstractmethod
    def add(
        self,
        text: str,
        *,
        category: str = "general",
        source: str = "extracted",
    ) -> MemoryRecord:
        """Persist a new memory (or return existing matching entry)."""
        ...

    @abstractmethod
    def search(
        self,
        query: str,
        *,
        limit: int = 3,
        min_score: float = 0.3,
    ) -> list[MemoryRecord]:
        """Search relevant memories ordered by descending relevance score."""
        ...

    @abstractmethod
    def list(
        self,
        limit: int = 100,
        *,
        query: str = "",
    ) -> list[MemoryRecord]:
        """List stored memories ordered by most recent first, optionally filtered."""
        ...

    @abstractmethod
    def update(
        self,
        memory_id: int,
        text: str,
        *,
        category: str | None = None,
    ) -> bool:
        """Update an existing memory's text (and optional category)."""
        ...

    @abstractmethod
    def delete(self, memory_id: int) -> bool:
        """Delete a memory by ID; returns True if deleted."""
        ...

    @abstractmethod
    def clear(self) -> int:
        """Delete all memories and return count removed."""
        ...

    @abstractmethod
    def export(self) -> list[dict[str, Any]]:
        """Return all memories as JSON-serializable dictionaries."""
        ...

    def record_conversation(self, started_at: str, summary: str) -> None:
        """Optional hook to record a session summary entry."""

    def close(self) -> None:
        """Close any underlying database handles cleanly."""
