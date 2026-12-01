"""Lazy tool registry loading tool plugins on first use."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from friday.interfaces.tool import Tool


class ToolRegistry:
    """Stores tool factories and instantiates them lazily on first lookup."""

    def __init__(self) -> None:
        self._factories: dict[str, Callable[[], Tool]] = {}
        self._instances: dict[str, Tool] = {}

    def register_factory(self, name: str, factory: Callable[[], Tool]) -> None:
        self._factories[name] = factory

    def register(self, tool: Tool) -> None:
        self._instances[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        if name in self._instances:
            return self._instances[name]
        factory = self._factories.get(name)
        if factory is None:
            return None
        inst = factory()
        self._instances[name] = inst
        return inst

    def names(self) -> list[str]:
        return sorted(set(self._factories.keys()) | set(self._instances.keys()))

    def list_tools(self) -> list[Tool]:
        return [t for n in self.names() if (t := self.get(n)) is not None]

    def ollama_tool_schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.params_schema,
                },
            }
            for t in self.list_tools()
        ]
