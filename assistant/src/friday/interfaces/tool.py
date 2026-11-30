"""Abstract tool plugin interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class ToolResult:
    """Outcome of executing a tool plugin."""

    ok: bool
    output: str
    data: dict[str, Any] = field(default_factory=dict)


class Tool(ABC):
    """Abstract interface for assistant tool plugins."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique tool identifier."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """Human- and LLM-readable tool description."""
        ...

    @abstractmethod
    async def execute(self, **kwargs: Any) -> ToolResult:
        """Execute the tool asynchronously."""
        ...
