"""Abstract plugin interfaces for the local AI assistant."""

from __future__ import annotations

from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.memory import MemoryRecord, MemoryStore
from friday.interfaces.search import PageContent, SearchError, SearchProvider, SearchResult
from friday.interfaces.tool import Tool, ToolResult

__all__ = [
    "ChatMessage",
    "LLMBackend",
    "MemoryRecord",
    "MemoryStore",
    "PageContent",
    "SearchError",
    "SearchProvider",
    "SearchResult",
    "Tool",
    "ToolResult",
]
