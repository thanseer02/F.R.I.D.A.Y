"""Unit tests for conversation history and token-budget trimming."""

from __future__ import annotations

from assistant.core.conversation import ConversationManager


def test_conversation_keeps_system_prompt_and_drops_oldest_turns() -> None:
    # Small budget with exact char-count estimator for deterministic trimming
    convo = ConversationManager(
        num_ctx=100,
        reserve_tokens=20,  # budget = 80 tokens
        system_prompt="SYS" * 5,  # 15 tokens
        token_estimator=len,
    )

    convo.add_user_message("A" * 30)
    convo.add_assistant_message("B" * 30)
    # Current total: 15 + 30 + 30 = 75 <= 80
    assert len(convo.get_messages()) == 3

    # Adding 25 more tokens exceeds 80 -> drops oldest ("A"*30), keeping system + "B"*30 + "C"*25
    convo.add_user_message("C" * 25)

    messages = convo.get_messages()
    assert messages[0].role == "system"
    assert messages[0].content == "SYS" * 5
    contents = [m.content for m in messages[1:]]
    assert contents == ["B" * 30, "C" * 25]
    assert convo.total_tokens() <= convo.token_budget


def test_recent_messages_returns_last_four_non_system_turns() -> None:
    convo = ConversationManager(num_ctx=4096, system_prompt="Be concise.")
    for idx in range(6):
        convo.add_user_message(f"u{idx}")

    recent = convo.recent_messages(4)
    assert [m.content for m in recent] == ["u2", "u3", "u4", "u5"]
