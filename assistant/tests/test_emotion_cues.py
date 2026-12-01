"""Unit tests for rule-based last-sentence emotion cue detection and thanks cue."""

from __future__ import annotations

import pytest

from friday.desktop.character.poses import detect_emotion_cue, is_thanks_message


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("I'm sorry, I couldn't find that file.", "apologetic"),
        ("Unfortunately, Ollama is unreachable right now.", "apologetic"),
        ("All steps finished cleanly. Congrats!", "very_happy"),
        ("Great work finishing your tasks!", "very_happy"),
        ("Would you like me to clarify that part?", "curious"),
        ("Sorry about the earlier typo. Everything is fixed and ready now.", None),
        ("Here is the summary of your configuration.", None),
        ("", None),
    ],
)
def test_detect_emotion_cue_last_sentence_only(reply: str, expected: str | None) -> None:
    assert detect_emotion_cue(reply) == expected


@pytest.mark.parametrize(
    ("user_msg", "expected"),
    [
        ("thanks!", True),
        ("Thank you so much", True),
        ("thx", True),
        ("What is the weather?", False),
    ],
)
def test_is_thanks_message(user_msg: str, expected: bool) -> None:
    assert is_thanks_message(user_msg) is expected
