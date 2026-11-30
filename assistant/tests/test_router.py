"""Unit tests for the hybrid rule-based + LLM-fallback router."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import pytest

from assistant.core.config import RouterSection
from assistant.core.router import route_message
from assistant.interfaces.llm import ChatMessage, LLMBackend


class FakeRouterLLM(LLMBackend):
    """Deterministic stub returning YES or NO for ambiguous messages."""

    def __init__(self, responses: dict[str, str]) -> None:
        self._responses = responses
        self.calls: list[tuple[str, float | None, int | None]] = []

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        user_msg = messages[-1].content
        self.calls.append((user_msg, temperature, num_predict))
        yield self._responses.get(user_msg, "NO")

    async def unload(self) -> None:
        return None


@pytest.mark.asyncio
async def test_router_on_20_labeled_samples() -> None:
    keywords = RouterSection().keywords
    # Ambiguous samples that don't match explicit keywords go to LLM fallback.
    llm_answers = {
        "Did the spacecraft land safely on the moon?": "YES",
        "Explain Python list comprehensions": "NO",
        "Write a haiku about autumn rain": "NO",
        "What is the capital of France?": "NO",
        "How do I reverse a linked list?": "NO",
        "Did Congress pass the new AI bill?": "YES",
    }
    llm = FakeRouterLLM(llm_answers)

    labeled_samples: list[tuple[str, str]] = [
        # 10 SEARCH samples (8 rule-based + 2 LLM fallback)
        ("What is the latest Python release?", "SEARCH"),
        ("Tell me today's top news", "SEARCH"),
        ("What is the weather in Tokyo?", "SEARCH"),
        ("Bitcoin price right now", "SEARCH"),
        ("Who is the CEO of Anthropic?", "SEARCH"),
        ("What was the Lakers game score?", "SEARCH"),
        ("What is the current interest rate?", "SEARCH"),
        ("Search for local SQLite benchmarks", "SEARCH"),
        ("Did the spacecraft land safely on the moon?", "SEARCH"),
        ("Did Congress pass the new AI bill?", "SEARCH"),
        # 10 CHAT samples (6 casual rule-based + 4 LLM fallback)
        ("hi", "CHAT"),
        ("Hello!", "CHAT"),
        ("How are you?", "CHAT"),
        ("Thanks", "CHAT"),
        ("Good morning!", "CHAT"),
        ("Tell me a joke", "CHAT"),
        ("Explain Python list comprehensions", "CHAT"),
        ("Write a haiku about autumn rain", "CHAT"),
        ("What is the capital of France?", "CHAT"),
        ("How do I reverse a linked list?", "CHAT"),
    ]
    assert len(labeled_samples) == 20

    for text, expected in labeled_samples:
        decision = await route_message(text, keywords=keywords, backend=llm)
        assert decision == expected, f"Failed for message: {text!r}"

    # Verify LLM was only invoked for the 6 ambiguous cases with temperature=0.0, num_predict=3
    assert len(llm.calls) == 6
    for _, temp, num_pred in llm.calls:
        assert temp == 0.0
        assert num_pred == 3
