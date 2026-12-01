"""User addressing rotation, capitalization rules, prompt builder, and rule-based commands."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import random
import re
from typing import Any, Literal

AddressMode = Literal["round_robin", "random_no_repeat"]
AddressFrequency = Literal["always", "often", "rarely", "never"]

VALID_ADDRESS_MODES = frozenset({"round_robin", "random_no_repeat"})
VALID_ADDRESS_FREQUENCIES = frozenset({"always", "often", "rarely", "never"})

FREQUENCY_PROBS: dict[str, float] = {
    "always": 1.0,
    "often": 2.0 / 3.0,
    "rarely": 0.25,
    "never": 0.0,
}

_SENTENCE_END_CHARS = frozenset({".", "!", "?", "\n"})


def normalize_names(names: Sequence[str] | str) -> list[str]:
    """Clean and deduplicate address names (case-insensitively) preserving order."""
    if isinstance(names, str):
        raw_items = names.split(",")
    else:
        raw_items = list(names)

    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        part = " ".join(str(item).strip().split())
        if not part:
            continue
        low = part.lower()
        if low in seen:
            continue
        seen.add(low)
        cleaned.append(part)
    return cleaned


def _format_sentence_case(raw_name: str, before_text: str) -> str:
    """Capitalize at sentence start; lowercase inside a sentence."""
    stripped_before = before_text.rstrip(" \t")
    at_start = (not stripped_before) or (stripped_before[-1] in _SENTENCE_END_CHARS)
    if at_start:
        return raw_name[:1].upper() + raw_name[1:].lower()
    return raw_name.lower()


def _strip_empty_name_placeholder(template: str) -> str:
    """Remove `{name}` and clean neighboring commas/spaces gracefully when omitted."""
    # Pattern 1: Leading "{name}, <next>" -> capitalize <next>
    out = re.sub(
        r"(^|[.!?]\s+|\n\s*)\{name\}\s*,\s*([A-Za-z])",
        lambda m: m.group(1) + m.group(2).upper(),
        template,
    )
    # Pattern 2: ", {name}" before punctuation or end
    out = re.sub(r"\s*,\s*\{name\}", "", out)
    # Pattern 3: Any remaining "{name}" with surrounding whitespace collapsed cleanly
    out = re.sub(
        r"[ \t]*\{name\}[ \t]*",
        lambda m: " " if m.group(0).startswith(" ") and m.group(0).endswith(" ") else "",
        out,
    )
    # Clean leftover spaces before punctuation (e.g. "Hi !" -> "Hi!")
    out = re.sub(r"\s+([,.!?])", r"\1", out)
    return re.sub(r"  +", " ", out).strip()


class AddressBook:
    """Rotates preferred user address names cleanly across scripted and LLM turns."""

    def __init__(
        self,
        names: Sequence[str] | None = None,
        *,
        mode: str = "random_no_repeat",
        last_index: int = -1,
        last_name: str = "",
        frequency: str = "often",
        rng: random.Random | None = None,
    ) -> None:
        self.names: list[str] = normalize_names(["boss", "sir", "tans"] if names is None else names)
        self.mode: AddressMode = mode if mode in VALID_ADDRESS_MODES else "random_no_repeat"  # type: ignore[assignment]
        self.frequency: AddressFrequency = (
            frequency if frequency in VALID_ADDRESS_FREQUENCIES else "often"  # type: ignore[assignment]
        )
        self.last_index = int(last_index)
        self.last_name = str(last_name or "")
        self._rng = rng or random.Random()

    def configure(
        self,
        *,
        names: Sequence[str] | None = None,
        mode: str | None = None,
        frequency: str | None = None,
    ) -> None:
        """Update active names, mode, or frequency immediately."""
        if names is not None:
            self.names = normalize_names(names)
            if self.last_index >= len(self.names):
                self.last_index = -1
        if mode is not None and mode in VALID_ADDRESS_MODES:
            self.mode = mode  # type: ignore[assignment]
        if frequency is not None and frequency in VALID_ADDRESS_FREQUENCIES:
            self.frequency = frequency  # type: ignore[assignment]

    def next_name(self) -> str:
        """Select and return the next name according to ``mode``."""
        if not self.names:
            return ""
        if len(self.names) == 1:
            self.last_index = 0
            self.last_name = self.names[0]
            return self.last_name

        if self.mode == "round_robin":
            next_idx = (self.last_index + 1) % len(self.names)
        else:
            last_low = self.last_name.lower()
            candidates = [
                idx
                for idx, val in enumerate(self.names)
                if idx != self.last_index and val.lower() != last_low
            ]
            if not candidates:
                candidates = [idx for idx in range(len(self.names)) if idx != self.last_index]
            next_idx = self._rng.choice(candidates)

        self.last_index = next_idx
        self.last_name = self.names[next_idx]
        return self.last_name

    def should_use_name(self) -> bool:
        """Decide whether a scripted message should include an address name."""
        if not self.names:
            return False
        prob = FREQUENCY_PROBS.get(self.frequency, FREQUENCY_PROBS["often"])
        if prob <= 0.0:
            return False
        if prob >= 1.0:
            return True
        return self._rng.random() < prob

    def format(self, template: str, *, force: bool = False) -> str:
        """Replace ``{name}`` with one rotated name (or omit cleanly based on frequency)."""
        if "{name}" not in template:
            return template

        if not self.names or (not force and not self.should_use_name()):
            return _strip_empty_name_placeholder(template)

        chosen = self.next_name()
        if not chosen:
            return _strip_empty_name_placeholder(template)

        idx = template.find("{name}")
        before = template[:idx]
        formatted_name = _format_sentence_case(chosen, before)
        replaced = before + formatted_name + template[idx + len("{name}") :]
        # If template somehow contained a second {name}, strip it cleanly so max 1 name per message.
        if "{name}" in replaced:
            replaced = _strip_empty_name_placeholder(replaced)
        return replaced

    def build_llm_address_instruction(self) -> str:
        """Build concise (<60 tokens) system-prompt guidance with this turn's rotated name."""
        if not self.names or self.frequency == "never":
            return ""
        chosen = self.next_name()
        if not chosen:
            return ""
        if len(self.names) == 1:
            joined = self.names[0]
        elif len(self.names) == 2:
            joined = f"{self.names[0]} or {self.names[1]}"
        else:
            joined = f"{', '.join(self.names[:-1])}, or {self.names[-1]}"
        return (
            f"Address the user as {joined} occasionally (about 1 in 3 replies, start or end only, "
            f"never every sentence, no invented nicknames). Do not put names in search queries or code. "
            f"This turn, if you use a name, use: {chosen}."
        )


@dataclass(frozen=True, slots=True)
class AddressCommand:
    """Structured command parsed from 'call me X' / 'stop calling me Y'."""

    action: Literal["add", "remove"]
    names: tuple[str, ...]


_ADD_ADDRESS_RE = re.compile(
    r"^(?:from\s+now\s+on\s*,?\s*|please\s+)?(?:call\s+me|address\s+me\s+as)\s+(.+)$",
    re.IGNORECASE,
)
_REMOVE_ADDRESS_RE = re.compile(
    r"^(?:please\s+)?(?:stop\s+calling\s+me|don'?t\s+call\s+me|do\s+not\s+call\s+me|remove\s+address\s+name)\s+(.+)$",
    re.IGNORECASE,
)

_NON_COMMAND_WORDS = frozenset(
    {
        "later",
        "soon",
        "tomorrow",
        "tonight",
        "today",
        "back",
        "when",
        "if",
        "whenever",
        "about",
        "before",
        "after",
        "at",
        "in",
        "on",
        "every",
        "maybe",
        "crazy",
        "right",
    }
)


def _split_candidate_names(raw: str) -> list[str]:
    text = raw.strip(" .!?\"'")
    if not text:
        return []
    # Reject sentences/clauses clearly not naming a title (e.g. "later about the report")
    first_word = text.split()[0].lower()
    if first_word in _NON_COMMAND_WORDS:
        return []
    lowered = text.lower()
    if any(
        marker in lowered
        for marker in (" about ", " tomorrow", " tonight", " when ", " minutes", " hours", "?")
    ):
        return []

    parts = re.split(r"\s*(?:,|\band\b|\bor\b)\s*", text, flags=re.IGNORECASE)
    names: list[str] = []
    for part in parts:
        clean = " ".join(part.strip(" .!?\"'").split())
        if not clean:
            continue
        words = clean.split()
        if len(words) > 2 or any(w.lower() in _NON_COMMAND_WORDS for w in words):
            return []
        names.append(clean)
    return normalize_names(names)


def parse_address_command(message: str) -> AddressCommand | None:
    """Parse 'call me X' or 'stop calling me Y' without calling an LLM."""
    text = " ".join(message.strip().split())
    if not text or "?" in text:
        return None

    stripped = text.rstrip(".! ")
    rem_m = _REMOVE_ADDRESS_RE.match(stripped)
    if rem_m:
        names = _split_candidate_names(rem_m.group(1))
        if names:
            return AddressCommand(action="remove", names=tuple(names))
        return None

    add_m = _ADD_ADDRESS_RE.match(stripped)
    if add_m:
        names = _split_candidate_names(add_m.group(1))
        if names:
            return AddressCommand(action="add", names=tuple(names))

    return None


def execute_address_command(
    cmd: AddressCommand,
    address_book: AddressBook,
    persona_cfg: Any | None = None,
    *,
    user_config_path: Path | None = None,
) -> str:
    """Apply an AddressCommand onto ``address_book`` + config and return confirmation."""
    current = list(address_book.names)
    lowered_map = {n.lower(): n for n in current}

    if cmd.action == "add":
        for name in cmd.names:
            if name.lower() not in lowered_map:
                current.append(name)
                lowered_map[name.lower()] = name
        address_book.configure(names=current)
        if persona_cfg is not None:
            persona_cfg.address_names = list(address_book.names)
        if user_config_path is not None:
            from friday.core.config import save_persona_config

            save_persona_config(
                user_config_path,
                address_names=address_book.names,
                address_mode=address_book.mode,
                address_frequency=address_book.frequency,
            )
        joined = " and ".join(cmd.names)
        return f"Okay, I'll call you {joined}."

    # action == "remove"
    remove_set = {n.lower() for n in cmd.names}
    updated = [n for n in current if n.lower() not in remove_set]
    address_book.configure(names=updated)
    if persona_cfg is not None:
        persona_cfg.address_names = list(address_book.names)
    if user_config_path is not None:
        from friday.core.config import save_persona_config

        save_persona_config(
            user_config_path,
            address_names=address_book.names,
            address_mode=address_book.mode,
            address_frequency=address_book.frequency,
        )
    quoted = ", ".join(f"'{n}'" for n in cmd.names)
    return f"Okay, I'll stop using {quoted}."
