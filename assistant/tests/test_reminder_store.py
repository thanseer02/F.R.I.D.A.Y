"""Unit tests for SQLite reminder and water log persistence."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from friday.core.config import WellnessSection
from friday.core.reminders.models import FixedTimesSchedule, IntervalSchedule, Reminder
from friday.core.reminders.store import ReminderStore


def test_schema_and_default_seed(tmp_path: Path) -> None:
    db_path = tmp_path / "reminders.db"
    store = ReminderStore(db_path)
    cfg = WellnessSection(eye_rest=True, daily_summary=True)
    store.initialize(cfg)

    reminders = store.list_reminders()
    kinds = {r.kind for r in reminders}
    assert {"water", "stretch", "eyes", "posture", "walk", "wind_down", "summary"} <= kinds
    assert all(r.id is not None for r in reminders)

    # Re-initializing does not duplicate seeded rows
    store.initialize(cfg)
    assert len(store.list_reminders()) == len(reminders)


def test_crud_toggle_and_delete(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.db")
    store.initialize()

    added = store.add_reminder(
        Reminder(
            id=None,
            kind="custom",
            title="Hydrate",
            schedule=IntervalSchedule(every_minutes=30),
        )
    )
    assert added.id is not None
    assert store.toggle_reminder(added.id, False)
    fetched = [r for r in store.list_reminders() if r.id == added.id][0]
    assert fetched.enabled is False

    fetched.schedule = FixedTimesSchedule(times=("15:00",))
    store.update_reminder(fetched)
    updated = [r for r in store.list_reminders() if r.id == added.id][0]
    assert isinstance(updated.schedule, FixedTimesSchedule)
    assert updated.schedule.times == ("15:00",)

    assert store.delete_reminder(added.id)
    assert all(r.id != added.id for r in store.list_reminders())


def test_water_log_and_7_day_history_and_events(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.db")
    store.initialize()

    today = date(2026, 6, 10)
    two_days_ago = today - timedelta(days=2)

    p1 = store.log_water(two_days_ago, delta=3, goal=8)
    assert p1.glasses == 3
    store.log_water(today, delta=1, goal=8)
    p_today = store.log_water(today, delta=2, goal=8)
    assert p_today.glasses == 3

    check_today = store.get_water_today(today, default_goal=8)
    assert check_today.glasses == 3

    history = store.get_water_history(today, days=7, default_goal=8)
    assert len(history) == 7
    assert history[-1].date == today.isoformat()
    assert history[-1].glasses == 3
    assert history[-3].glasses == 3
    assert history[0].glasses == 0

    store.log_event(1, "drank", timestamp=datetime(2026, 6, 10, 10, 0))
    store.log_event(1, "snoozed", timestamp=datetime(2026, 6, 10, 11, 0))
    events = store.list_events(limit=10)
    assert len(events) == 2
    assert events[0]["action"] == "snoozed"
    assert events[1]["action"] == "drank"
