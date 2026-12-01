"""Unit tests for time-aware greetings, variants, and user name resolution."""

from __future__ import annotations

from datetime import datetime, timedelta
import random

from friday.core.greetings import (
    goodbye_message,
    resolve_user_name,
    startup_greeting,
    time_of_day,
)
from friday.core.smalltalk_data import TIME_GREETINGS


def test_time_of_day_boundaries() -> None:
    assert time_of_day(datetime(2026, 12, 1, 4, 59)) == "night"
    assert time_of_day(datetime(2026, 12, 1, 5, 0)) == "morning"
    assert time_of_day(datetime(2026, 12, 1, 11, 59)) == "morning"
    assert time_of_day(datetime(2026, 12, 1, 12, 0)) == "afternoon"
    assert time_of_day(datetime(2026, 12, 1, 16, 59)) == "afternoon"
    assert time_of_day(datetime(2026, 12, 1, 17, 0)) == "evening"
    assert time_of_day(datetime(2026, 12, 1, 21, 59)) == "evening"
    assert time_of_day(datetime(2026, 12, 1, 22, 0)) == "night"


def test_five_variants_per_period_and_never_repeats_last() -> None:
    for period, variants in TIME_GREETINGS.items():
        assert len(variants) >= 5, f"{period} must have at least 5 variants"

    now = datetime(2026, 12, 1, 9, 0)
    yesterday = now - timedelta(days=1)
    first_id = TIME_GREETINGS["morning"][0][0]

    for seed in range(25):
        greeting = startup_greeting(
            now=now,
            user_name="Alex",
            last_seen=yesterday,
            first_run=False,
            last_variant=first_id,
            rng=random.Random(seed),
        )
        assert greeting.variant_id != first_id
        assert "Alex" in greeting.text
        assert greeting.animation == "wave"
        assert len(greeting.suggestions) == 4


def test_first_run_returning_and_same_day_greetings() -> None:
    now = datetime(2026, 12, 1, 14, 0)

    first = startup_greeting(now=now, user_name="Tanseer", first_run=True)
    assert "Friday" in first.text
    assert "local assistant" in first.text
    assert first.animation == "wave"

    returning = startup_greeting(
        now=now,
        user_name="Tanseer",
        last_seen=now - timedelta(days=5),
        first_run=False,
    )
    assert "welcome back" in returning.text.lower()
    assert "Tanseer" in returning.text

    same_day = startup_greeting(
        now=now,
        user_name="",
        last_seen=now - timedelta(hours=2),
        first_run=False,
    )
    assert any(k in same_day.text.lower() for k in ("back again", "hey again", "right back"))
    assert ", !" not in same_day.text
    assert ", —" not in same_day.text


def test_user_name_handling_and_goodbye() -> None:
    assert resolve_user_name("  Samira Khan  ", os_fallback="osuser") == "Samira"
    assert resolve_user_name("", os_fallback="Tanseer") == "Tanseer"
    assert resolve_user_name("", os_fallback="") == ""

    bye_named = goodbye_message(datetime(2026, 12, 1, 18, 0), user_name="Samira")
    assert "Samira" in bye_named
    bye_anon = goodbye_message(datetime(2026, 12, 1, 23, 30), user_name="")
    assert ", !" not in bye_anon
