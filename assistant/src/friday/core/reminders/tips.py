"""Local wellness tip library with non-repeating shuffle and user JSON extension."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import random
from typing import TYPE_CHECKING

from friday.core.address import _strip_empty_name_placeholder

if TYPE_CHECKING:
    from friday.core.address import AddressBook

BUNDLED_TIPS_PATH = Path(__file__).resolve().parent / "tips_data.json"

REMINDER_MESSAGES: dict[str, list[str]] = {
    "water": [
        "Time for some water, {name}.",
        "Hydration check, {name} — grab a glass of water.",
        "A few sips of water right now will keep you feeling fresh.",
    ],
    "stretch": [
        "Stretch break, {name}!",
        "Time to stand up and stretch for a minute, {name}.",
        "Step back from the desk for a quick stretch.",
    ],
    "eyes": [
        "20-20-20 eye rest, {name}: look 20 feet away for 20 seconds.",
        "Give your eyes a quick break from the screen, {name}.",
        "Look toward a distant spot and blink slowly for 20 seconds.",
    ],
    "posture": [
        "Quick posture check, {name}: drop your shoulders and uncross your legs.",
        "Sit tall and relax your neck for a moment.",
    ],
    "walk": [
        "Short walk break, {name} — step around for a few minutes.",
        "Time for a brief walk to refresh your energy.",
    ],
    "wind_down": [
        "Wind-down time, {name}: consider dimming screens and wrapping up.",
        "Time to start winding down for the evening.",
    ],
    "summary": [
        "Daily water check-in, {name}: here is how today's log looks.",
    ],
    "task": [
        "Task due, {name}: {title}",
        "Gentle reminder, {name} — '{title}' is due now.",
        "Task reminder: {title}",
    ],
    "custom": [
        "Reminder for you, {name}: {title}",
        "Reminder: {title}",
    ],
}


def friendly_message_for_reminder(
    kind: str,
    title: str,
    *,
    address_book: AddressBook | None = None,
    rng: random.Random | None = None,
) -> str:
    """Pick a friendly message variant for the given reminder kind."""
    generator = rng or random.Random()
    pool = REMINDER_MESSAGES.get(kind)
    if not pool:
        return title
    chosen = generator.choice(pool).replace("{title}", title)
    if address_book is not None:
        return address_book.format(chosen)
    return _strip_empty_name_placeholder(chosen)


class TipLibrary:
    """Loads bundled wellness tips, merges optional user JSON, and avoids repeats."""

    def __init__(
        self,
        *,
        bundled_path: Path | None = None,
        user_tips_path: Path | None = None,
        rng: random.Random | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._rng = rng or random.Random()
        self._logger = logger or logging.getLogger("friday.wellness.tips")
        self._tips: dict[str, list[str]] = {}
        self._unused: dict[str, list[int]] = {}

        self._load_file(bundled_path or BUNDLED_TIPS_PATH, required=True)
        if user_tips_path is not None and user_tips_path.is_file():
            self._load_file(user_tips_path, required=False)

    def _load_file(self, path: Path, *, required: bool) -> None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Tips JSON root must be an object.")
            for category, entries in raw.items():
                if not isinstance(category, str) or not isinstance(entries, list):
                    continue
                clean_cat = category.strip().lower()
                bucket = self._tips.setdefault(clean_cat, [])
                for item in entries:
                    if isinstance(item, str) and item.strip():
                        text = item.strip()
                        if text not in bucket:
                            bucket.append(text)
        except Exception as exc:
            if required:
                raise
            self._logger.warning("Ignoring invalid user tips file %s: %s", path, exc)

    def categories(self) -> list[str]:
        """Return all available tip categories."""
        return sorted(self._tips.keys())

    def total_tips(self) -> int:
        """Return total number of loaded tips across all categories."""
        return sum(len(items) for items in self._tips.values())

    def tips_in_category(self, category: str) -> list[str]:
        """Return tips in ``category``."""
        return list(self._tips.get(category.strip().lower(), []))

    def next_tip(self, category: str) -> str:
        """Return a random tip from ``category`` without repeating until exhausted."""
        cat = category.strip().lower()
        items = self._tips.get(cat)
        if not items:
            # Fall back to water or any available category
            for fallback_cat in ("water", *self._tips.keys()):
                if self._tips.get(fallback_cat):
                    cat = fallback_cat
                    items = self._tips[cat]
                    break
        if not items:
            return "Take a quiet breath and stretch your shoulders."

        remaining = self._unused.get(cat)
        if not remaining:
            remaining = list(range(len(items)))
            self._rng.shuffle(remaining)
            self._unused[cat] = remaining

        idx = remaining.pop()
        return items[idx]
