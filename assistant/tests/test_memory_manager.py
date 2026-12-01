"""Tests for MemoryManager, explicit commands, safety filters, extraction, and 250-token prompt budget."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import pytest

from friday.core.config import MemorySection
from friday.core.memory_manager import (
    MemoryManager,
    contains_secret,
    is_sensitive_detail,
    parse_memory_command,
)
from friday.core.prompt_builder import build_memory_block, estimate_tokens, inject_memories_into_messages
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.plugins.memory.sqlite_store import SQLiteMemoryStore


class _FakeExtractBackend(LLMBackend):
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls: int = 0

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        idx = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        yield self.responses[idx]

    async def unload(self) -> None:
        return None


def test_prompt_builder_enforces_250_token_budget(tmp_path) -> None:
    store = SQLiteMemoryStore(tmp_path / "m.db")
    try:
        for i in range(12):
            store.add(
                f"Detailed user background preference number {i} covering local workflow automation tools and editors "
                * 3,
                category="preference",
                source="explicit",
            )
        records = store.list(limit=12)
        block = build_memory_block(records, token_budget=250)
        assert block
        assert estimate_tokens(block) <= 250
        assert "never repeat unprompted" in block

        msgs = [
            ChatMessage(role="system", content="You are Friday."),
            ChatMessage(role="user", content="Help me configure my editor."),
        ]
        injected = inject_memories_into_messages(msgs, records, token_budget=250)
        assert len(injected) == 2
        assert injected[0].role == "system"
        assert "Background user facts" in injected[0].content
        injected_block = injected[0].content.split("\n\n", 1)[1]
        assert estimate_tokens(injected_block) <= 250
    finally:
        store.close()


def test_retrieve_skips_greetings_smalltalk_and_commands(tmp_path) -> None:
    store = SQLiteMemoryStore(tmp_path / "m.db")
    try:
        store.add("User loves espresso coffee", category="preference", source="explicit")
        mgr = MemoryManager(store, MemorySection(enabled=True, min_score=0.0))

        for skipped in ["hi", "Hello!", "thanks", "how are you?", "remember that I like tea", "forget coffee"]:
            assert mgr.retrieve(skipped) == []
    finally:
        store.close()


def test_secret_and_sensitive_filters() -> None:
    assert contains_secret("my password is hunter2")
    assert contains_secret("openai api key sk-abcdef1234567890abcdef")
    assert contains_secret("card 4111 2222 3333 4444")
    assert contains_secret("ssn 123-45-6789")
    assert not contains_secret("I prefer dark mode and Python")

    assert is_sensitive_detail("I was diagnosed with diabetes")
    assert is_sensitive_detail("my salary is 120000 and bank balance is 5000")
    assert not is_sensitive_detail("I work from home on Fridays")


def test_explicit_memory_commands_respect_secrets_and_health(tmp_path) -> None:
    store = SQLiteMemoryStore(tmp_path / "m.db")
    try:
        mgr = MemoryManager(store, MemorySection(enabled=True, min_score=0.0))

        # Secret blocked even on explicit remember
        secret_cmd = parse_memory_command("remember that my api key is sk-1234567890abcdef1234")
        assert secret_cmd is not None
        reply = mgr.handle_command(secret_cmd)
        assert "password" in reply.lower() or "api key" in reply.lower()
        assert store.list() == []

        # Sensitive health allowed ONLY on explicit remember that
        health_cmd = parse_memory_command("remember that I am allergic to peanuts")
        assert health_cmd is not None
        reply = mgr.handle_command(health_cmd)
        assert "remember" in reply.lower()
        assert len(store.list()) == 1

        # List command
        list_cmd = parse_memory_command("what do you remember about me?")
        assert list_cmd is not None
        listed = mgr.handle_command(list_cmd)
        assert "allergic to peanuts" in listed

        # Forget command
        forget_cmd = parse_memory_command("forget peanuts")
        assert forget_cmd is not None
        forgot = mgr.handle_command(forget_cmd)
        assert "1" in forgot
        assert store.list() == []
    finally:
        store.close()


@pytest.mark.asyncio
async def test_extract_and_store_single_call_ignores_malformed_and_filters_sensitive(tmp_path) -> None:
    store = SQLiteMemoryStore(tmp_path / "m.db")
    try:
        store.add("User lives in Seattle", category="fact", source="explicit")
        mgr = MemoryManager(store, MemorySection(enabled=True, extract_on_exit=True))

        # 1. Malformed JSON should be ignored safely without throwing
        bad_backend = _FakeExtractBackend(["not valid json at all"])
        saved_bad = await mgr.extract_and_store(
            [
                ChatMessage(role="user", content="I moved recently."),
                ChatMessage(role="assistant", content="Where did you move?"),
            ],
            bad_backend,
        )
        assert saved_bad == 0
        assert bad_backend.calls == 1

        # 2. Valid JSON with secret, unsolicited sensitive detail, near-dup, and valid new fact
        payload = """
        [
          {"text": "User lives in Seattle.", "category": "fact"},
          {"text": "User password is mysecret123", "category": "general"},
          {"text": "User takes blood pressure prescription", "category": "health"},
          {"text": "User prefers dark theme in editors", "category": "preference"}
        ]
        """
        good_backend = _FakeExtractBackend([payload])
        saved = await mgr.extract_and_store(
            [
                ChatMessage(role="user", content="I prefer dark theme in editors"),
                ChatMessage(role="assistant", content="Got it!"),
            ],
            good_backend,
        )
        assert good_backend.calls == 1
        assert saved == 1
        texts = [r.text for r in store.list()]
        assert "User prefers dark theme in editors" in texts
        assert not any("mysecret123" in t for t in texts)
        assert not any("blood pressure" in t for t in texts)
    finally:
        store.close()
