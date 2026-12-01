from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from friday.core.reminders.state import ReminderStateStore


def test_fixed_time_reminder_fires_once_across_restarts(tmp_path: Path) -> None:
    state_path = tmp_path / "reminder_state.json"
    now = datetime(2026, 12, 1, 9, 0, 0)

    store1 = ReminderStateStore(state_path)
    assert not store1.fired_today(1, now.date())
    store1.mark_fired(1, now)
    assert store1.fired_today(1, now.date())

    # Simulate app restart with a fresh ReminderStateStore reading the same file
    store2 = ReminderStateStore(state_path)
    assert store2.fired_today(1, (now + timedelta(hours=3)).date())
    # Next day it should not be marked as fired today
    assert not store2.fired_today(1, (now + timedelta(days=1)).date())


def test_atomic_write_survives_simulated_crash(tmp_path: Path) -> None:
    state_path = tmp_path / "reminder_state.json"
    store = ReminderStateStore(state_path)
    now = datetime(2026, 12, 1, 10, 0, 0)
    store.mark_fired(1, now)
    original = state_path.read_text(encoding="utf-8")

    # Simulate os.replace failing mid-save
    with patch("os.replace", side_effect=OSError("disk full")):
        try:
            store.mark_fired(2, now)
        except OSError:
            pass

    assert state_path.read_text(encoding="utf-8") == original
    data = json.loads(state_path.read_text(encoding="utf-8"))
    assert "1" in data.get("last_fired", {})


def test_clock_jump_detection_and_catchup_collapse(tmp_path: Path) -> None:
    state_path = tmp_path / "reminder_state.json"
    store = ReminderStateStore(state_path)

    t0_wall = datetime(2026, 12, 1, 12, 0, 0)
    t0_mono = 1000.0
    assert not store.record_check(now_wall=t0_wall, now_mono=t0_mono)

    # Normal 30s tick
    assert not store.record_check(
        now_wall=t0_wall + timedelta(seconds=30),
        now_mono=t0_mono + 30.0,
    )

    # Wall clock jumped forward 3 hours while monotonic only advanced 5 seconds (e.g. sleep/NTP)
    jumped = store.record_check(
        now_wall=t0_wall + timedelta(hours=3, seconds=30),
        now_mono=t0_mono + 35.0,
    )
    assert jumped is True
