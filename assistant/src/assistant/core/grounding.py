"""Prompt builder for grounded answers with inline source citations."""

from __future__ import annotations

from collections.abc import Sequence

from assistant.interfaces.llm import ChatMessage
from assistant.interfaces.search import PageContent

GROUNDING_INSTRUCTION = (
    "Answer ONLY from these sources. Cite sources inline like [1], [2]. "
    "If the sources do not answer the question, explicitly say that the provided "
    "sources do not contain the answer."
)


def format_sources_block(sources: Sequence[PageContent]) -> str:
    """Format fetched page contents as numbered reference blocks."""
    blocks: list[str] = []
    for idx, src in enumerate(sources, start=1):
        body = src.text.strip() or "(No text extracted)"
        blocks.append(f"[{idx}] {src.title} ({src.url})\n{body}")
    return "\n\n".join(blocks)


def format_sources_footer(sources: Sequence[PageContent]) -> str:
    """Format a compact list of cited URLs for printing after the answer."""
    if not sources:
        return ""
    lines = ["Sources:"]
    for idx, src in enumerate(sources, start=1):
        lines.append(f"[{idx}] {src.title} - {src.url}")
    return "\n".join(lines)


def build_grounded_messages(
    question: str,
    sources: Sequence[PageContent],
    history: Sequence[ChatMessage] = (),
) -> list[ChatMessage]:
    """Build ephemeral prompt messages grounded strictly in retrieved sources."""
    messages: list[ChatMessage] = []
    for msg in history:
        if msg.role == "system":
            continue
        messages.append(msg)

    sources_block = format_sources_block(sources)
    messages.insert(0, ChatMessage(role="system", content=GROUNDING_INSTRUCTION))
    messages.append(
        ChatMessage(
            role="user",
            content=f"Sources:\n{sources_block}\n\nQuestion: {question}",
        )
    )
    return messages
