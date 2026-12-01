"""Unit tests for instant local small-talk matching and fall-through guards."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import datetime

import pytest

from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig
from friday.core.greetings import match_smalltalk, smalltalk_reply
from friday.interfaces.llm import ChatMessage, LLMBackend


class NeverCalledBackend(LLMBackend):
    def __init__(self) -> None:
        self.called = False

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        self.called = True
        yield "should not run"

    async def unload(self) -> None:
        return None


@pytest.mark.parametrize(
    "phrase",
    [
        "hi",
        "hello!",
        "hey 😊",
        "hiya",
        "good morning",
        "good afternoon!",
        "good evening",
        "good night",
        "how are you?",
        "how are you doing",
        "how's it going?",
        "what's up",
        "sup",
        "who are you?",
        "what's your name?",
        "what can you do?",
        "thanks!",
        "thank you so much 🙏",
        "ok",
        "okay",
        "bye!",
        "goodbye",
        "see you",
        "help",
        "hi friday, how are you?",
        "hey Friday, what's up!",
    ],
)
def test_smalltalk_matches_20_plus_phrases_and_combined_messages(phrase: str) -> None:
    now = datetime(2026, 12, 1, 10, 0)
    reply = smalltalk_reply(phrase, now=now, user_name="Tanseer", persona_name="Friday")
    assert reply is not None and len(reply) > 0


def test_smalltalk_capability_and_identity_responses() -> None:
    who = smalltalk_reply("who are you?", persona_name="Friday")
    assert who is not None and "Friday" in who

    caps = smalltalk_reply("what can you do", persona_name="Friday")
    assert caps is not None
    assert "search" in caps.lower()
    assert "friday" in caps.lower()


@pytest.mark.parametrize(
    "real_query",
    [
        "hi, what's the latest news about OpenAI",
        "hello, explain recursion",
        "hey what is photosynthesis",
        "good morning, what is the weather today?",
        "thanks, can you write a Python function?",
        "help me debug this SQLite query",
        "hi Friday, summarize PEP 703",
    ],
)
def test_mixed_or_real_questions_fall_through_to_normal_pipeline(real_query: str) -> None:
    assert smalltalk_reply(real_query, user_name="Tanseer", persona_name="Friday") is None


def test_smalltalk_animations() -> None:
    assert match_smalltalk("hi").animation == "wave"
    assert match_smalltalk("bye").animation == "wave"
    assert match_smalltalk("thanks!").animation == "happy"


@pytest.mark.asyncio
async def test_chat_engine_handles_smalltalk_without_llm_and_stores_history() -> None:
    backend = NeverCalledBackend()
    engine = ChatEngine(backend, config=AssistantConfig())

    events = [ev async for ev in engine.send_message("thanks!")]
    assert backend.called is False
    assert events[0].type == "status"
    assert events[0].data["phase"] == "smalltalk"
    assert events[0].data["animation"] == "happy"
    assert events[-1].type == "done"
    assert events[-1].data["smalltalk"] is True

    history = engine.get_history()
    assert [m.role for m in history] == ["system", "user", "assistant"]
    assert history[1].content == "thanks!"
