"""Hybrid rule-based + optional strict LLM-fallback router deciding CHAT vs SEARCH."""

from __future__ import annotations

from collections.abc import Sequence
import re
from typing import Literal

from friday.interfaces.llm import ChatMessage, LLMBackend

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

EXPLANATION_PREFIXES = (
    "what is ",
    "what are ",
    "what was ",
    "what were ",
    "define ",
    "explain ",
    "how does ",
    "how do ",
    "why does ",
    "why do ",
    "describe ",
)

EXPLICIT_SEARCH_PREFIXES = (
    "search ",
    "search for ",
    "look up ",
    "google ",
)

YEAR_OR_DATE_RE = re.compile(
    r"(?:"
    r"\b(?:19|20)\d{2}\b"
    r"|\b\d{4}-\d{1,2}-\d{1,2}\b"
    r"|\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b"
    r"|\b(?:jan|january|feb|february|mar|march|apr|april|may|jun|june|"
    r"jul|july|aug|august|sep|september|oct|october|nov|november|dec|december)"
    r"\s+\d{1,2}(?:,?\s+\d{4})?\b"
    r")"
)


def _matches_keyword(text_lower: str, keyword: str) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    pattern = r"(?<!\w)" + re.escape(kw) + r"(?!\w)"
    return re.search(pattern, text_lower) is not None


def _has_time_sensitive_signal(text_lower: str, keywords: Sequence[str]) -> bool:
    if any(_matches_keyword(text_lower, kw) for kw in keywords):
        return True
    return YEAR_OR_DATE_RE.search(text_lower) is not None


def rule_based_route(
    message: str,
    keywords: Sequence[str],
) -> RouteDecision | None:
    """Return 'SEARCH' or 'CHAT' for clear rules, or None only when genuinely unsure."""
    normalized = " ".join(message.strip().lower().split())
    if not normalized:
        return "CHAT"

    if any(normalized.startswith(prefix) for prefix in EXPLICIT_SEARCH_PREFIXES):
        return "SEARCH"

    if _has_time_sensitive_signal(normalized, keywords):
        return "SEARCH"

    stripped_punct = normalized.rstrip("!?., ")
    if stripped_punct in CASUAL_EXACT_OR_PREFIX:
        return "CHAT"

    if any(normalized.startswith(prefix) for prefix in EXPLANATION_PREFIXES):
        return "CHAT"

    return None


async def _ask_llm_yes_no(message: str, backend: LLMBackend) -> RouteDecision:
    prompt = [
        ChatMessage(
            role="system",
            content=(
                "Answer ONLY YES or NO. Default to NO. "
                "Answer YES ONLY if the user's message clearly requires live, "
                "real-time, or post-cutoff current information (such as today's news, "
                "live prices, current weather, or recent events). "
                "For definitions, general knowledge, coding, or explanations, answer NO."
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
        if re.match(r"^YES\b", answer):
            return "SEARCH"
        return "CHAT"
    except Exception:
        return "CHAT"


async def route_message(
    message: str,
    *,
    keywords: Sequence[str],
    backend: LLMBackend | None = None,
    use_llm_fallback: bool = False,
) -> RouteDecision:
    """Route a message to CHAT or SEARCH.

    Uses time-sensitive keywords and date/year rules first. Only calls the LLM
    fallback when ``use_llm_fallback`` is True and the rules are unsure.
    """
    decision = rule_based_route(message, keywords)
    if decision is not None:
        return decision
    if not use_llm_fallback or backend is None:
        return "CHAT"
    return await _ask_llm_yes_no(message, backend)
