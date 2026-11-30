"""Hybrid rule-based + LLM-fallback router deciding CHAT vs SEARCH."""

from __future__ import annotations

from collections.abc import Sequence
import re
from typing import Literal

from assistant.interfaces.llm import ChatMessage, LLMBackend

RouteDecision = Literal["CHAT", "SEARCH"]

CASUAL_EXACT_OR_PREFIX = (
    "hi",
    "hello",
    "hey",
    "good morning",
    "good afternoon",
    "good evening",
    "how are you",
    "thanks",
    "thank you",
    "bye",
    "goodbye",
    "ok",
    "okay",
    "cool",
    "tell me a joke",
)

EXPLICIT_SEARCH_PREFIXES = (
    "search ",
    "search for ",
    "look up ",
    "google ",
)


def _matches_keyword(text_lower: str, keyword: str) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    pattern = r"(?<!\w)" + re.escape(kw) + r"(?!\w)"
    return re.search(pattern, text_lower) is not None


def rule_based_route(
    message: str,
    keywords: Sequence[str],
) -> RouteDecision | None:
    """Return 'SEARCH' or 'CHAT' for high-confidence rules, or None if unsure."""
    normalized = " ".join(message.strip().lower().split())
    if not normalized:
        return "CHAT"

    if any(normalized.startswith(prefix) for prefix in EXPLICIT_SEARCH_PREFIXES):
        return "SEARCH"

    if any(_matches_keyword(normalized, kw) for kw in keywords):
        return "SEARCH"

    stripped_punct = normalized.rstrip("!?., ")
    if stripped_punct in CASUAL_EXACT_OR_PREFIX:
        return "CHAT"

    return None


async def _ask_llm_yes_no(message: str, backend: LLMBackend) -> RouteDecision:
    prompt = [
        ChatMessage(
            role="system",
            content=(
                "Classify whether the user's message requires live or up-to-date "
                "internet search. Reply ONLY with YES or NO."
            ),
        ),
        ChatMessage(role="user", content=message),
    ]
    try:
        chunks: list[str] = []
        async for chunk in backend.chat(
            prompt,
            stream=False,
            temperature=0.0,
            num_predict=3,
        ):
            chunks.append(chunk)
        answer = "".join(chunks).strip().upper()
        if answer.startswith("YES"):
            return "SEARCH"
        return "CHAT"
    except Exception:
        return "CHAT"


async def route_message(
    message: str,
    *,
    keywords: Sequence[str],
    backend: LLMBackend | None = None,
) -> RouteDecision:
    """Route a user message to CHAT or SEARCH using rules first, LLM fallback if unsure."""
    decision = rule_based_route(message, keywords)
    if decision is not None:
        return decision
    if backend is None:
        return "CHAT"
    return await _ask_llm_yes_no(message, backend)
