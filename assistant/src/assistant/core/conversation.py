"""Conversation history manager with token-budget trimming."""

from __future__ import annotations

from collections.abc import Callable
from math import ceil

from assistant.interfaces.llm import ChatMessage


def default_token_estimator(text: str) -> int:
    """Fast zero-dependency token count approximation (~4 chars/token + message overhead)."""
    return max(1, ceil(len(text) / 4)) + 4


class ConversationManager:
    """Maintains chat history within a fixed context window budget."""

    def __init__(
        self,
        *,
        num_ctx: int = 4096,
        reserve_tokens: int = 512,
        system_prompt: str | None = None,
        token_estimator: Callable[[str], int] | None = None,
    ) -> None:
        if reserve_tokens >= num_ctx:
            raise ValueError("reserve_tokens must be smaller than num_ctx.")
        self._num_ctx = num_ctx
        self._reserve_tokens = reserve_tokens
        self._budget = num_ctx - reserve_tokens
        self._estimate = token_estimator or default_token_estimator
        self._system_message: ChatMessage | None = (
            ChatMessage(role="system", content=system_prompt) if system_prompt else None
        )
        self._messages: list[ChatMessage] = []

    @property
    def token_budget(self) -> int:
        """Maximum prompt tokens allowed for stored history (including system prompt)."""
        return self._budget

    def estimate_message_tokens(self, message: ChatMessage) -> int:
        """Estimate tokens consumed by a single ChatMessage."""
        return self._estimate(message.content)

    def total_tokens(self) -> int:
        """Estimate total tokens currently stored in system + non-system messages."""
        total = self.estimate_message_tokens(self._system_message) if self._system_message else 0
        total += sum(self.estimate_message_tokens(msg) for msg in self._messages)
        return total

    def add_user_message(self, content: str) -> None:
        """Append a plain user message and trim oldest history if over budget."""
        self._messages.append(ChatMessage(role="user", content=content))
        self._trim_to_budget()

    def add_assistant_message(self, content: str) -> None:
        """Append an assistant message and trim oldest history if over budget."""
        self._messages.append(ChatMessage(role="assistant", content=content))
        self._trim_to_budget()

    def _trim_to_budget(self) -> None:
        """Drop oldest non-system messages first while preserving the system prompt."""
        sys_tokens = (
            self.estimate_message_tokens(self._system_message) if self._system_message else 0
        )
        available = max(0, self._budget - sys_tokens)

        running = sum(self.estimate_message_tokens(msg) for msg in self._messages)
        while len(self._messages) > 1 and running > available:
            removed = self._messages.pop(0)
            running -= self.estimate_message_tokens(removed)

    def get_messages(self) -> list[ChatMessage]:
        """Return ordered messages (system prompt first if present)."""
        if self._system_message is not None:
            return [self._system_message, *self._messages]
        return list(self._messages)

    def recent_messages(self, limit: int = 4) -> list[ChatMessage]:
        """Return up to the last ``limit`` non-system messages."""
        if limit <= 0:
            return []
        return list(self._messages[-limit:])
