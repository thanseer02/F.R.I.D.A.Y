"""Local memory manager: explicit commands, secrets filter, FTS5 retrieval, and exit extraction."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
from typing import Any, Literal

from friday.core.address import parse_address_command
from friday.core.config import MemorySection
from friday.core.greetings import match_smalltalk
from friday.core.reminders.parser import parse_reminder_command
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.memory import MemoryRecord, MemoryStore

_WORD_RE = re.compile(r"[a-z0-9]+")

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:password|passphrase|passcode|pin\s*code|pwd)\b", re.IGNORECASE),
    re.compile(r"\b(?:api[ _-]?key|secret[ _-]?key|access[ _-]?token|auth[ _-]?token|bearer\s+\S+)\b", re.IGNORECASE),
    re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{12,}|AKIA[0-9A-Z]{12,}|xox[bpa]-[A-Za-z0-9-]{10,})\b"),
    re.compile(r"\b(?:\d[ -]*?){13,16}\b"),  # credit/debit card numbers
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN pattern
    re.compile(r"\b(?:ssn|social\s+security|passport\s*(?:no|number|#)|aadhaar|driver'?s\s+licen[cs]e\s*(?:no|number|#))\b", re.IGNORECASE),
)

_SENSITIVE_PATTERN = re.compile(
    r"\b(?:diagnosis|diagnosed|medication|prescription|dosage|symptom|blood\s+pressure|"
    r"bank\s+account|routing\s+number|salary|income|credit\s+score|tax\s+return|mortgage|bankruptcy)\b",
    re.IGNORECASE,
)

_REMEMBER_RE = re.compile(
    r"^(?:please\s+)?remember\s+(?:that\s+|:\s*)(.+)$",
    re.IGNORECASE,
)
_FORGET_RE = re.compile(
    r"^(?:please\s+)?forget\s+(?:that\s+|about\s+)?(.+)$",
    re.IGNORECASE,
)
_LIST_MEMORIES_RE = re.compile(
    r"^(?:what\s+do\s+you\s+(?:remember|know)\s+about\s+me|"
    r"what\s+do\s+you\s+remember|"
    r"(?:list|show)\s+(?:all\s+|my\s+)?memor(?:y|ies))\b",
    re.IGNORECASE,
)

_EXTRACTION_SYSTEM_PROMPT = (
    "Extract up to 5 durable user facts or preferences from the conversation. "
    "Exclude greetings, one-off tasks, secrets, passwords, API keys, card/ID numbers, and health/financial details. "
    'Respond ONLY with a JSON array of objects: [{"text": "...", "category": "preference|fact|project|routine"}]. '
    "Return [] if nothing durable is worth saving."
)


def contains_secret(text: str) -> bool:
    """Return True if text appears to contain a password, key, card, or ID number."""
    return any(pat.search(text) for pat in _SECRET_PATTERNS)


def is_sensitive_detail(text: str) -> bool:
    """Return True if text mentions unsolicited health or financial details."""
    return bool(_SENSITIVE_PATTERN.search(text))


def _infer_category(text: str) -> str:
    low = text.lower()
    if any(w in low for w in ("prefer", "like", "love", "hate", "favorite", "favourite", "short answers")):
        return "preference"
    if any(w in low for w in ("project", "repo", "codebase", "working on", "app", "building")):
        return "project"
    if any(w in low for w in ("morning", "evening", "daily", "every day", "routine", "usually")):
        return "routine"
    return "fact"


def _token_set(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if len(w) >= 2}


def is_duplicate_memory(candidate: str, existing: Sequence[MemoryRecord]) -> bool:
    """Return True if ``candidate`` matches or heavily overlaps an existing memory."""
    clean = " ".join(candidate.strip().split()).lower()
    if not clean:
        return True
    cand_tokens = _token_set(clean)
    for rec in existing:
        rec_low = " ".join(rec.text.strip().split()).lower()
        if rec_low == clean:
            return True
        rec_tokens = _token_set(rec_low)
        if cand_tokens and rec_tokens:
            union = cand_tokens | rec_tokens
            inter = cand_tokens & rec_tokens
            if len(inter) / len(union) >= 0.80:
                return True
    return False


@dataclass(frozen=True, slots=True)
class MemoryCommand:
    """Rule-based memory command parsed from user chat input."""

    action: Literal["remember", "forget", "list"]
    text: str = ""
    query: str = ""


def parse_memory_command(message: str) -> MemoryCommand | None:
    """Parse explicit memory commands without an LLM, or return None."""
    text = " ".join(message.strip().split())
    if not text:
        return None
    stripped = text.rstrip(".! ")

    if _LIST_MEMORIES_RE.match(stripped.rstrip("? ")):
        return MemoryCommand(action="list")

    if "?" in text:
        return None

    rem_m = _REMEMBER_RE.match(stripped)
    if rem_m:
        fact = rem_m.group(1).strip(" .")
        if fact and not re.match(r"^(?:when|why|how|where|who)\b", fact, re.IGNORECASE):
            return MemoryCommand(action="remember", text=fact)

    fgt_m = _FORGET_RE.match(stripped)
    if fgt_m:
        topic = fgt_m.group(1).strip(" .")
        if topic and topic.lower() not in {"it", "this", "everything"} and not topic.lower().startswith("to "):
            return MemoryCommand(action="forget", query=topic)

    return None


def _parse_extracted_json(raw_reply: str) -> list[tuple[str, str]]:
    """Parse LLM JSON array safely; ignore malformed responses cleanly."""
    text = raw_reply.strip()
    if not text:
        return []
    # Strip optional markdown code fences
    fence_match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        parsed: Any = json.loads(text[start : end + 1])
    except Exception:
        return []

    if not isinstance(parsed, list):
        return []

    facts: list[tuple[str, str]] = []
    valid_cats = {"preference", "fact", "project", "routine", "general"}
    for item in parsed[:5]:
        if isinstance(item, str):
            clean = " ".join(item.strip().split())
            if clean:
                facts.append((clean, _infer_category(clean)))
        elif isinstance(item, dict):
            raw_t = item.get("text")
            if not isinstance(raw_t, str):
                continue
            clean = " ".join(raw_t.strip().split())
            if not clean:
                continue
            raw_c = str(item.get("category") or "general").strip().lower()
            cat = raw_c if raw_c in valid_cats else _infer_category(clean)
            facts.append((clean, cat))
    return facts


class MemoryManager:
    """Coordinates retrieval, rule-based commands, secret filtering, and exit extraction."""

    def __init__(
        self,
        store: MemoryStore | None,
        config: MemorySection | None = None,
    ) -> None:
        self.store = store
        self.config = config or MemorySection()

    def retrieve(self, user_message: str) -> list[MemoryRecord]:
        """Return top relevant memories, or [] for disabled/smalltalk/greetings/commands."""
        if not self.config.enabled or self.store is None:
            return []

        stripped = user_message.strip()
        if not stripped:
            return []

        # Greetings, small talk, reminders, address & memory commands never touch retrieval.
        if (
            match_smalltalk(stripped) is not None
            or parse_reminder_command(stripped) is not None
            or parse_address_command(stripped) is not None
            or parse_memory_command(stripped) is not None
        ):
            return []

        return self.store.search(
            stripped,
            limit=self.config.max_retrieved,
            min_score=self.config.min_score,
        )

    def handle_command(self, cmd: MemoryCommand) -> str:
        """Execute an explicit rule-based memory command with zero LLM calls."""
        if self.store is None:
            return "Local memory storage is not configured."

        if cmd.action == "list":
            items = self.store.list(limit=25)
            if not items:
                return "I haven't saved any memories about you yet."
            lines = ["Here is what I remember:"]
            for idx, item in enumerate(items, start=1):
                lines.append(f"{idx}. [{item.category}] {item.text}")
            return "\n".join(lines)

        if cmd.action == "remember":
            if contains_secret(cmd.text):
                return "For your safety, I don't store passwords, API keys, card numbers, or ID numbers."
            existing = self.store.list(limit=500)
            if is_duplicate_memory(cmd.text, existing):
                return f"I already remember that: {cmd.text}"
            saved = self.store.add(
                cmd.text,
                category=_infer_category(cmd.text),
                source="explicit",
            )
            return f"Okay, I'll remember: {saved.text}"

        # cmd.action == "forget"
        to_delete: dict[int, MemoryRecord] = {}
        for rec in self.store.search(cmd.query, limit=10, min_score=0.2):
            to_delete[rec.id] = rec
        for rec in self.store.list(limit=20, query=cmd.query):
            to_delete[rec.id] = rec

        if not to_delete:
            return f"I couldn't find any saved memory matching '{cmd.query}'."

        deleted_count = 0
        for rec_id in to_delete:
            if self.store.delete(rec_id):
                deleted_count += 1
        noun = "memory" if deleted_count == 1 else "memories"
        return f"Forgot {deleted_count} {noun} matching '{cmd.query}'."

    async def extract_and_store(
        self,
        conversation: Sequence[ChatMessage],
        backend: LLMBackend,
        *,
        started_at: str = "",
    ) -> int:
        """Run ONE exit LLM extraction call across non-trivial conversation turns."""
        if not self.config.enabled or not self.config.extract_on_exit or self.store is None:
            return 0

        dialogue = [m for m in conversation if m.role in {"user", "assistant"} and m.content.strip()]
        if len(dialogue) < 2:
            return 0

        # Skip pure smalltalk-only sessions so greetings/smalltalk never trigger extraction
        user_turns = [m.content.strip() for m in dialogue if m.role == "user"]
        if all(match_smalltalk(u) is not None for u in user_turns):
            return 0

        transcript = "\n".join(f"{m.role}: {m.content[:400]}" for m in dialogue[-12:])
        prompt = [
            ChatMessage(role="system", content=_EXTRACTION_SYSTEM_PROMPT),
            ChatMessage(role="user", content=transcript),
        ]

        chunks: list[str] = []
        try:
            async for chunk in backend.chat(prompt, stream=False, temperature=0.1, num_predict=220):
                chunks.append(chunk)
        except Exception:
            return 0

        facts = _parse_extracted_json("".join(chunks))
        if not facts:
            return 0

        existing = list(self.store.list(limit=500))
        added_count = 0
        stored_texts: list[str] = []
        for text, cat in facts[:5]:
            if contains_secret(text) or is_sensitive_detail(text):
                continue
            if is_duplicate_memory(text, existing):
                continue
            rec = self.store.add(text, category=cat, source="extracted")
            existing.append(rec)
            stored_texts.append(rec.text)
            added_count += 1

        if stored_texts:
            ts = started_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            summary = "; ".join(stored_texts[:3])
            self.store.record_conversation(ts, summary)

        return added_count
