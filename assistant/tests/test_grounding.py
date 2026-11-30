"""Unit tests for grounded prompt formatting and source citations."""

from __future__ import annotations

from assistant.core.grounding import (
    GROUNDING_INSTRUCTION,
    build_grounded_messages,
    format_sources_footer,
)
from assistant.interfaces.llm import ChatMessage
from assistant.interfaces.search import PageContent


def test_grounding_prompt_format_and_citations() -> None:
    sources = [
        PageContent(
            title="Python 3.13 Release",
            url="https://example.com/py313",
            text="Python 3.13 introduced experimental free-threaded mode.",
        ),
        PageContent(
            title="Release Notes",
            url="https://example.com/notes",
            text="JIT compiler is disabled by default.",
        ),
    ]
    history = [
        ChatMessage(role="system", content="Old system prompt should be replaced."),
        ChatMessage(role="user", content="Hi"),
        ChatMessage(role="assistant", content="Hello!"),
    ]

    messages = build_grounded_messages(
        "What did Python 3.13 introduce?",
        sources,
        history=history,
    )

    assert messages[0].role == "system"
    assert messages[0].content == GROUNDING_INSTRUCTION
    assert "Answer ONLY from these sources" in messages[0].content
    assert "[1]" in messages[0].content

    # Prior conversation turns are preserved after system prompt.
    assert messages[1] == ChatMessage(role="user", content="Hi")
    assert messages[2] == ChatMessage(role="assistant", content="Hello!")

    final_user = messages[-1]
    assert final_user.role == "user"
    assert "[1] Python 3.13 Release (https://example.com/py313)" in final_user.content
    assert "[2] Release Notes (https://example.com/notes)" in final_user.content
    assert "Question: What did Python 3.13 introduce?" in final_user.content


def test_format_sources_footer() -> None:
    footer = format_sources_footer(
        [PageContent(title="Docs", url="https://docs.python.org", text="...")]
    )
    assert footer == "Sources:\n[1] Docs - https://docs.python.org"
