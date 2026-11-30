"""Abstract plugin interfaces for the local AI assistant."""

from __future__ import annotations

from assistant.interfaces.llm import ChatMessage, LLMBackend
from assistant.interfaces.search import PageContent, SearchError, SearchProvider, SearchResult
from assistant.interfaces.tool import Tool, ToolResult

__all__ = [
    "ChatMessage",
    "LLMBackend",
    "PageContent",
    "SearchError",
    "SearchProvider",
    "SearchResult",
    "Tool",
    "ToolResult",
]
