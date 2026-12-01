"""Abstract tool plugin interface with risk levels and parameter schemas."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

RiskLevel = Literal["read", "write", "system"]


@dataclass(frozen=True, slots=True)
class ToolResult:
    """Outcome of executing a tool plugin."""

    ok: bool
    output: str
    data: dict[str, Any] = field(default_factory=dict)


class Tool(ABC):
    """Abstract interface for sandboxed assistant tool plugins."""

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

    @property
    def params_schema(self) -> dict[str, Any]:
        """JSON-schema-like dict describing accepted parameters."""
        return {"type": "object", "properties": {}, "required": []}

    @property
    def risk_level(self) -> RiskLevel:
        """Permission tier: 'read', 'write', or 'system'."""
        return "read"

    @property
    def always_ask(self) -> bool:
        """Return True if this tool must ask every time regardless of 'Always allow'."""
        return self.risk_level == "system"

    @abstractmethod
    async def run(self, args: dict[str, Any]) -> ToolResult:
        """Execute the tool asynchronously with validated ``args``."""
        ...

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Backwards-compatible alias for ``run(kwargs)``."""
        return await self.run(kwargs)
