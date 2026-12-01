"""Memory skill exposing explicit remember/recall/forget triggers through SkillRegistry."""

from __future__ import annotations

import asyncio
from typing import Any

from friday.core.memory_manager import MemoryManager, parse_memory_command
from friday.core.skills.registry import Skill
from friday.interfaces.tool import RiskLevel, ToolResult


class MemorySkill(Skill):
    """Rule-based memory skill delegating to MemoryManager."""

    def __init__(self, memory_manager: MemoryManager | None = None) -> None:
        self._memory_manager = memory_manager

    @property
    def name(self) -> str:
        return "memory"

    @property
    def triggers(self) -> tuple[str, ...]:
        return ("remember that", "what do you remember about", "forget")

    @property
    def risk_level(self) -> RiskLevel:
        return "read"

    def matches(self, user_text: str) -> dict[str, Any] | None:
        cmd = parse_memory_command(user_text)
        if cmd is None:
            return None
        return {"command": cmd}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        if self._memory_manager is None:
            return ToolResult(ok=False, output="Memory store is not configured.")
        cmd = args.get("command")
        if cmd is None:
            return ToolResult(ok=False, output="Invalid memory command.")
        reply = await asyncio.to_thread(self._memory_manager.handle_command, cmd)
        return ToolResult(ok=True, output=reply)
