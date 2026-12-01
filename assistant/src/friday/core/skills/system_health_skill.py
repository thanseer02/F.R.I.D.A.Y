"""System health skill reusing core/stats.py."""

from __future__ import annotations

from typing import Any

from friday.core.skills.registry import Skill
from friday.core.stats import collect_stats, format_stats
from friday.interfaces.tool import RiskLevel, ToolResult


class SystemHealthSkill(Skill):
    """Reports local Friday + Ollama + system resource health."""

    def __init__(self, ollama_host: str = "http://localhost:11434") -> None:
        self._ollama_host = ollama_host

    @property
    def name(self) -> str:
        return "system_health"

    @property
    def triggers(self) -> tuple[str, ...]:
        return ("system health", "health check", "resource stats")

    @property
    def risk_level(self) -> RiskLevel:
        return "read"

    async def run(self, args: dict[str, Any]) -> ToolResult:
        stats = await collect_stats(self._ollama_host)
        return ToolResult(ok=True, output=format_stats(stats))
