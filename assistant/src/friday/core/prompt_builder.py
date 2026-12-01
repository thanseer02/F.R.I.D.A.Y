"""Token-budgeted system prompt builder for background long-term memories."""

from __future__ import annotations

from collections.abc import Sequence
from math import ceil

from friday.interfaces.llm import ChatMessage
from friday.interfaces.memory import MemoryRecord

_MEMORY_HEADER = (
    "Background user facts (use subtly only when directly relevant; never repeat unprompted):"
)


def estimate_tokens(text: str) -> int:
    """Fast zero-dependency token estimate (~4 chars per token)."""
    stripped = text.strip()
    if not stripped:
        return 0
    return max(1, ceil(len(stripped) / 4))


def build_memory_block(
    memories: Sequence[MemoryRecord],
    *,
    token_budget: int = 250,
) -> str:
    """Format retrieved memories strictly within ``token_budget`` tokens."""
    if not memories or token_budget <= 0:
        return ""

    header_tokens = estimate_tokens(_MEMORY_HEADER)
    if header_tokens >= token_budget:
        return ""

    lines = [_MEMORY_HEADER]
    used_tokens = header_tokens

    for mem in memories:
        clean_text = " ".join(mem.text.strip().split())
        if not clean_text:
            continue
        candidate = f"- {clean_text}"
        cand_tokens = estimate_tokens(candidate)
        if used_tokens + cand_tokens > token_budget:
            break
        lines.append(candidate)
        used_tokens += cand_tokens

    if len(lines) == 1:
        return ""
    return "\n".join(lines)


def inject_memories_into_messages(
    messages: Sequence[ChatMessage],
    memories: Sequence[MemoryRecord],
    *,
    token_budget: int = 250,
) -> list[ChatMessage]:
    """Return a copy of ``messages`` with background memories in the system prompt."""
    block = build_memory_block(memories, token_budget=token_budget)
    if not block:
        return list(messages)

    result = list(messages)
    if result and result[0].role == "system":
        result[0] = ChatMessage(role="system", content=f"{result[0].content}\n\n{block}")
    else:
        result.insert(0, ChatMessage(role="system", content=block))
    return result
