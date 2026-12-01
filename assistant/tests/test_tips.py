"""Unit tests for the local wellness tip library and user extensions."""

from __future__ import annotations

import json
from pathlib import Path
import random

from friday.core.reminders.tips import TipLibrary, friendly_message_for_reminder


def test_bundled_library_has_at_least_60_tips_across_8_categories() -> None:
    lib = TipLibrary(rng=random.Random(42))
    cats = lib.categories()
    assert len(cats) == 8
    for expected in ("water", "stretch", "eyes", "posture", "movement", "sleep", "breathing", "snacks"):
        assert expected in cats
    assert lib.total_tips() >= 60


def test_tips_do_not_repeat_until_category_exhausted() -> None:
    lib = TipLibrary(rng=random.Random(123))
    water_tips = lib.tips_in_category("water")
    seen = [lib.next_tip("water") for _ in range(len(water_tips))]
    assert len(set(seen)) == len(water_tips)
    # Next cycle can yield tips again without failing
    extra = lib.next_tip("water")
    assert extra in water_tips


def test_user_json_merges_and_invalid_json_is_ignored(tmp_path: Path) -> None:
    valid_path = tmp_path / "user_tips.json"
    valid_path.write_text(
        json.dumps({"water": ["Custom bottle tip by my desk."]}),
        encoding="utf-8",
    )
    lib_merged = TipLibrary(user_tips_path=valid_path, rng=random.Random(1))
    assert "Custom bottle tip by my desk." in lib_merged.tips_in_category("water")

    bad_path = tmp_path / "broken.json"
    bad_path.write_text("{not valid json", encoding="utf-8")
    lib_fallback = TipLibrary(user_tips_path=bad_path, rng=random.Random(1))
    assert lib_fallback.total_tips() >= 60


def test_tips_contain_no_medical_or_diet_claims() -> None:
    lib = TipLibrary()
    forbidden = ("calorie", "calories", "weight loss", "lose weight", "diet", "diagnos", "cure", "prescri")
    for cat in lib.categories():
        for tip in lib.tips_in_category(cat):
            low = tip.lower()
            for word in forbidden:
                assert word not in low, f"Forbidden term {word!r} in tip: {tip!r}"


def test_friendly_message_for_reminder() -> None:
    msg = friendly_message_for_reminder("water", "Water", rng=random.Random(0))
    assert isinstance(msg, str) and len(msg) > 5
    custom = friendly_message_for_reminder("custom", "Stand for a call", rng=random.Random(0))
    assert "Stand for a call" in custom
