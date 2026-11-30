"""Unit tests for the hybrid time-sensitive + strict LLM-fallback router."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import pytest

from friday.core.config import RouterSection
from friday.core.router import route_message
from friday.interfaces.llm import ChatMessage, LLMBackend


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
async def test_definitions_and_explanations_stay_chat_while_time_sensitive_search() -> None:
    keywords = RouterSection().keywords
    # Even if an aggressive LLM would say YES, explanations never trigger search.
    aggressive_llm = FakeRouterLLM(
        {
            "what is photosynthesis": "YES",
            "explain recursion": "YES",
            "how does a car engine work": "YES",
        }
    )

    chat_cases = [
        "what is photosynthesis",
        "explain recursion",
        "how does a car engine work",
    ]
    for msg in chat_cases:
        assert (
            await route_message(
                msg,
                keywords=keywords,
                backend=aggressive_llm,
                use_llm_fallback=True,
            )
            == "CHAT"
        )

    search_cases = [
        "latest news about OpenAI",
        "weather today",
        "bitcoin price",
    ]
    for msg in search_cases:
        assert (
            await route_message(
                msg,
                keywords=keywords,
                backend=aggressive_llm,
                use_llm_fallback=True,
            )
            == "SEARCH"
        )

    # All 6 cases were resolved by rules with zero LLM calls.
    assert aggressive_llm.calls == []


@pytest.mark.asyncio
async def test_default_router_disables_llm_fallback() -> None:
    keywords = RouterSection().keywords
    llm = FakeRouterLLM({"Did Congress pass the new AI bill?": "YES"})

    decision = await route_message(
        "Did Congress pass the new AI bill?",
        keywords=keywords,
        backend=llm,
        use_llm_fallback=False,
    )
    assert decision == "CHAT"
    assert llm.calls == []


@pytest.mark.asyncio
async def test_router_on_20_labeled_samples_with_fallback_enabled() -> None:
    keywords = RouterSection().keywords
    llm_answers = {
        "Did the spacecraft land safely on the moon?": "YES",
        "Write a haiku about autumn rain": "NO",
        "Who won the Nobel Prize in 1901?": "NO",
        "Convert 5 kilometers to miles": "NO",
        "Draft a polite decline email": "NO",
        "Did Congress pass the new AI bill?": "YES",
    }
    llm = FakeRouterLLM(llm_answers)

    labeled_samples: list[tuple[str, str]] = [
        # 10 SEARCH samples (8 rule-based keywords/dates + 2 LLM fallback)
        ("What is the latest Python release?", "SEARCH"),
        ("Tell me today's top news", "SEARCH"),
        ("What is the weather in Tokyo?", "SEARCH"),
        ("Bitcoin price right now", "SEARCH"),
        ("Who won the election in 2024?", "SEARCH"),
        ("What was the Lakers game score?", "SEARCH"),
        ("What is the current interest rate?", "SEARCH"),
        ("What happened this week in tech?", "SEARCH"),
        ("Did the spacecraft land safely on the moon?", "SEARCH"),
        ("Did Congress pass the new AI bill?", "SEARCH"),
        # 10 CHAT samples (7 rule-based casual/explanations + 3 LLM fallback)
        ("hi", "CHAT"),
        ("Hello!", "CHAT"),
        ("How are you?", "CHAT"),
        ("Thanks", "CHAT"),
        ("what is photosynthesis", "CHAT"),
        ("explain recursion", "CHAT"),
        ("how does a car engine work", "CHAT"),
        ("Write a haiku about autumn rain", "CHAT"),
        ("Convert 5 kilometers to miles", "CHAT"),
        ("Draft a polite decline email", "CHAT"),
    ]
    assert len(labeled_samples) == 20

    for text, expected in labeled_samples:
        decision = await route_message(
            text,
            keywords=keywords,
            backend=llm,
            use_llm_fallback=True,
        )
        assert decision == expected, f"Failed for message: {text!r}"

    assert len(llm.calls) == 5
    for _, temp, num_pred in llm.calls:
        assert temp == 0.0
        assert num_pred == 3
