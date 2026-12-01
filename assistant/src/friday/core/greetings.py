"""Pure-Python greeting generator and instant local small-talk matcher."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
import random
import re
from typing import Literal

from friday.core.address import AddressBook, _strip_empty_name_placeholder
from friday.core.smalltalk_data import (
    ERROR_TEMPLATES,
    FIRST_RUN_GREETING,
    GOODBYE_VARIANTS,
    RETURNING_GREETINGS,
    SAME_DAY_GREETINGS,
    SMALLTALK_REPLIES,
    TIME_GREETINGS,
)
from friday.platform.autostart import get_os_user_first_name

TimeOfDay = Literal["morning", "afternoon", "evening", "night"]

DEFAULT_SUGGESTIONS = [
    "Latest news",
    "Tell me a fun fact",
    "Help me write something",
    "Search the web",
]

_EMOJI_AND_PUNCT_RE = re.compile(r"[^\w\s']+", re.UNICODE)
_CLAUSE_SPLIT_RE = re.compile(r"[,;!?.\n]+")

_INTENT_PHRASES: dict[str, str] = {
    "hi": "hi",
    "hi there": "hi",
    "hello": "hi",
    "hello there": "hi",
    "hey": "hi",
    "hey there": "hi",
    "hiya": "hi",
    "yo": "hi",
    "good morning": "morning",
    "morning": "morning",
    "good afternoon": "afternoon",
    "afternoon": "afternoon",
    "good evening": "evening",
    "evening": "evening",
    "good night": "night",
    "goodnight": "night",
    "how are you": "how_are_you",
    "how are you doing": "how_are_you",
    "how's it going": "how_are_you",
    "hows it going": "how_are_you",
    "how r u": "how_are_you",
    "how do you do": "how_are_you",
    "what's up": "whats_up",
    "whats up": "whats_up",
    "wassup": "whats_up",
    "sup": "whats_up",
    "who are you": "who_are_you",
    "what's your name": "who_are_you",
    "whats your name": "who_are_you",
    "what is your name": "who_are_you",
    "what can you do": "what_can_you_do",
    "what do you do": "what_can_you_do",
    "thanks": "thanks",
    "thank you": "thanks",
    "thanks a lot": "thanks",
    "thank you so much": "thanks",
    "thx": "thanks",
    "ty": "thanks",
    "ok": "ack",
    "okay": "ack",
    "cool": "ack",
    "got it": "ack",
    "alright": "ack",
    "sounds good": "ack",
    "bye": "bye",
    "goodbye": "bye",
    "see you": "bye",
    "see ya": "bye",
    "see you later": "bye",
    "cya": "bye",
    "help": "help",
}

_INTENT_ANIMATION: dict[str, str] = {
    "hi": "wave",
    "morning": "wave",
    "afternoon": "wave",
    "evening": "wave",
    "night": "wave",
    "bye": "wave",
    "thanks": "happy",
    "how_are_you": "happy",
    "whats_up": "happy",
    "who_are_you": "idle",
    "what_can_you_do": "idle",
    "ack": "idle",
    "help": "idle",
}

_GREETING_PREFIXES = (
    "hi there",
    "hello there",
    "hey there",
    "good morning",
    "good afternoon",
    "good evening",
    "good night",
    "hi",
    "hello",
    "hey",
    "hiya",
    "ok",
    "okay",
    "thanks",
    "thank you",
)


@dataclass(frozen=True, slots=True)
class Greeting:
    """Startup greeting payload rendered in the bubble and chat panel."""

    text: str
    animation: str
    suggestions: list[str]
    variant_id: str = ""


@dataclass(frozen=True, slots=True)
class SmalltalkMatch:
    """Matched local small-talk reply and associated character animation."""

    reply: str
    animation: str
    intent: str


def time_of_day(now: datetime | None = None) -> TimeOfDay:
    """Return morning (5-12), afternoon (12-17), evening (17-22), or night (22-5)."""
    dt = now or datetime.now()
    hour = dt.hour
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def resolve_user_name(
    configured_name: str = "",
    os_fallback: str | None = None,
) -> str:
    """Resolve user first name from config or OS account, or return '' if unavailable."""
    cleaned = configured_name.strip()
    if cleaned:
        return cleaned.split()[0]
    fallback = os_fallback if os_fallback is not None else get_os_user_first_name()
    cleaned_fb = fallback.strip()
    if not cleaned_fb:
        return ""
    return cleaned_fb.split()[0]


def _pick_non_repeating(
    variants: Sequence[tuple[str, str]],
    last_variant: str | None,
    rng: random.Random,
) -> tuple[str, str]:
    pool = [v for v in variants if v[0] != last_variant] or list(variants)
    return rng.choice(pool)


def _format_text(
    template: str,
    user_name: str,
    persona_name: str,
    *,
    address_book: AddressBook | None = None,
) -> str:
    text = template.replace("{persona_name}", persona_name)
    if address_book is not None:
        return address_book.format(text)
    if user_name:
        return text.replace("{name}", user_name)
    return _strip_empty_name_placeholder(text)


def format_error_message(
    message: str,
    *,
    address_book: AddressBook | None = None,
    ollama_offline: bool = False,
    rng: random.Random | None = None,
) -> str:
    """Format a user-facing error bubble/notice using rotated address names."""
    generator = rng or random.Random()
    if ollama_offline:
        tpl = generator.choice(ERROR_TEMPLATES["ollama_offline"])
    else:
        tpl = generator.choice(ERROR_TEMPLATES["generic"]).replace("{message}", message)
    if address_book is not None:
        return address_book.format(tpl)
    return _strip_empty_name_placeholder(tpl)


def startup_greeting(
    now: datetime | None = None,
    user_name: str = "",
    last_seen: str | datetime | None = None,
    first_run: bool = True,
    *,
    last_variant: str | None = None,
    suggestions: Sequence[str] | None = None,
    returning_after_days: int = 3,
    persona_name: str = "Friday",
    address_book: AddressBook | None = None,
    rng: random.Random | None = None,
) -> Greeting:
    """Build a time- and history-aware startup greeting without calling an LLM."""
    current = now or datetime.now()
    generator = rng or random.Random()
    chips = list(suggestions) if suggestions is not None else list(DEFAULT_SUGGESTIONS)

    if first_run:
        vid, tpl = FIRST_RUN_GREETING
        return Greeting(
            text=_format_text(tpl, user_name, persona_name, address_book=address_book),
            animation="wave",
            suggestions=chips,
            variant_id=vid,
        )

    last_dt: datetime | None = None
    if isinstance(last_seen, datetime):
        last_dt = last_seen
    elif isinstance(last_seen, str) and last_seen.strip():
        try:
            last_dt = datetime.fromisoformat(last_seen)
        except ValueError:
            last_dt = None

    if last_dt is not None:
        # Align tz-awareness if one side is naive and the other aware
        cmp_now = current.replace(tzinfo=None) if current.tzinfo and not last_dt.tzinfo else current
        cmp_last = last_dt.replace(tzinfo=None) if last_dt.tzinfo and not current.tzinfo else last_dt
        elapsed_days = (cmp_now - cmp_last).total_seconds() / 86400.0

        if elapsed_days > returning_after_days:
            vid, tpl = _pick_non_repeating(RETURNING_GREETINGS, last_variant, generator)
            return Greeting(
                text=_format_text(tpl, user_name, persona_name, address_book=address_book),
                animation="wave",
                suggestions=chips,
                variant_id=vid,
            )

        if cmp_last.date() == cmp_now.date():
            vid, tpl = _pick_non_repeating(SAME_DAY_GREETINGS, last_variant, generator)
            return Greeting(
                text=_format_text(tpl, user_name, persona_name, address_book=address_book),
                animation="wave",
                suggestions=chips,
                variant_id=vid,
            )

    period = time_of_day(current)
    vid, tpl = _pick_non_repeating(TIME_GREETINGS[period], last_variant, generator)
    return Greeting(
        text=_format_text(tpl, user_name, persona_name, address_book=address_book),
        animation="wave",
        suggestions=chips,
        variant_id=vid,
    )


def goodbye_message(
    now: datetime | None = None,
    user_name: str = "",
    *,
    persona_name: str = "Friday",
    address_book: AddressBook | None = None,
    rng: random.Random | None = None,
) -> str:
    """Return a brief time-aware goodbye message."""
    period = time_of_day(now)
    generator = rng or random.Random()
    tpl = generator.choice(GOODBYE_VARIANTS[period])
    return _format_text(tpl, user_name, persona_name, address_book=address_book)


def _strip_persona(clause: str, persona_lower: str) -> str:
    tokens = [tok for tok in clause.split() if tok != persona_lower]
    return " ".join(tokens)


def _match_single_clause(clause: str, persona_lower: str) -> str | None:
    cleaned = _EMOJI_AND_PUNCT_RE.sub(" ", clause.lower())
    cleaned = _strip_persona(" ".join(cleaned.split()), persona_lower)
    if not cleaned:
        return None
    if cleaned in _INTENT_PHRASES:
        return _INTENT_PHRASES[cleaned]

    # Allow combined prefix + second clause without punctuation, e.g. "hi how are you"
    for prefix in _GREETING_PREFIXES:
        if cleaned.startswith(prefix + " "):
            rest = cleaned[len(prefix) + 1 :].strip()
            if rest in _INTENT_PHRASES:
                return _INTENT_PHRASES[rest]
    return None


def match_smalltalk(
    message: str,
    now: datetime | None = None,
    user_name: str = "",
    *,
    persona_name: str = "Friday",
    address_book: AddressBook | None = None,
    rng: random.Random | None = None,
) -> SmalltalkMatch | None:
    """Match pure small talk or return None if the message needs the normal pipeline."""
    raw = message.strip()
    if not raw:
        return None

    persona_lower = persona_name.strip().lower() or "friday"
    parts = [p.strip() for p in _CLAUSE_SPLIT_RE.split(raw) if p.strip()]
    if not parts:
        return None

    intents: list[str] = []
    for part in parts:
        # Ignore standalone emoji/punctuation-only chunks or persona-only vocatives
        normalized = _EMOJI_AND_PUNCT_RE.sub(" ", part.lower())
        normalized = _strip_persona(" ".join(normalized.split()), persona_lower)
        if not normalized:
            continue
        intent = _match_single_clause(part, persona_lower)
        if intent is None:
            # Any non-smalltalk clause (e.g. a real question) must fall through!
            return None
        intents.append(intent)

    if not intents:
        return None

    # Prefer the more specific non-greeting intent if combined (e.g. "hi, how are you" -> how_are_you)
    chosen_intent = intents[-1]
    if len(intents) > 1 and intents[-1] in {"hi", "morning", "afternoon", "evening", "night"}:
        chosen_intent = intents[0]

    generator = rng or random.Random()
    reply_tpl = generator.choice(SMALLTALK_REPLIES[chosen_intent])
    animation = "wave" if "hi" in intents or "bye" in intents else _INTENT_ANIMATION[chosen_intent]
    return SmalltalkMatch(
        reply=_format_text(reply_tpl, user_name, persona_name, address_book=address_book),
        animation=animation,
        intent=chosen_intent,
    )


def smalltalk_reply(
    message: str,
    now: datetime | None = None,
    user_name: str = "",
    *,
    persona_name: str = "Friday",
    address_book: AddressBook | None = None,
    rng: random.Random | None = None,
) -> str | None:
    """Return an instant small-talk reply, or None to fall through to router/LLM."""
    match = match_smalltalk(
        message,
        now=now,
        user_name=user_name,
        persona_name=persona_name,
        address_book=address_book,
        rng=rng,
    )
    return match.reply if match is not None else None
