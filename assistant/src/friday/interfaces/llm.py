"""Abstract LLM backend interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Literal

Role = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """Single message in a chat conversation."""

    role: Role
    content: str


class LLMBackend(ABC):
    """Abstract interface that all local LLM backends must implement."""

    @abstractmethod
    def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        """Generate assistant text chunks for the given conversation history."""
        ...

    @abstractmethod
    async def unload(self) -> None:
        """Unload the model from memory and release backend resources."""
        ...
