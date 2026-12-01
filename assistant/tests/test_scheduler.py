"""Unit tests for the pure-Python wellness reminder scheduler."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from friday.core.config import WellnessSection
from friday.core.reminders.models import (
    FixedTimesSchedule,
    IntervalSchedule,
    OneOffSchedule,
    Reminder,
)
from friday.core.reminders.scheduler import (
    deterministic_jitter_seconds,
    find_missed_reminders,
    is_in_active_hours,
    is_in_quiet_hours,
    next_due,
    next_occurrence_for_reminder,
)


def _cfg(**overrides: object) -> WellnessSection:
    return WellnessSection(jitter_minutes=0, **overrides)  # type: ignore[arg-type]


def test_fixed_times_and_midnight_rollover() -> None:
    cfg = _cfg(active_start="09:00", active_end="22:00", quiet_start="22:30", quiet_end="08:30")
    rem = Reminder(
        id=1,
        kind="water",
        title="Drink water",
        schedule=FixedTimesSchedule(times=("09:30", "17:00")),
    )
    morning = datetime(2026, 6, 10, 8, 0)
    assert next_occurrence_for_reminder(rem, morning, cfg) == datetime(2026, 6, 10, 9, 30)

    late = datetime(2026, 6, 10, 21, 0)
    assert next_occurrence_for_reminder(rem, late, cfg) == datetime(2026, 6, 11, 9, 30)


def test_interval_schedule_respects_active_hours_and_quiet_hours() -> None:
    cfg = _cfg(active_start="09:00", active_end="20:00", quiet_start="19:30", quiet_end="08:30")
    rem = Reminder(
        id=2,
        kind="stretch",
        title="Stretch",
        schedule=IntervalSchedule(every_minutes=60, start_time="08:00", end_time="22:00"),
    )
    now = datetime(2026, 6, 10, 18, 30)
    # 18:30 slot skipped or matched at 19:00 because interval starts at max(09:00, 08:00)=09:00 -> hourly 09:00..20:00; 19:30+ quiet blocks 20:00
    assert next_occurrence_for_reminder(rem, now, cfg) == datetime(2026, 6, 10, 19, 0)
    after_19 = datetime(2026, 6, 10, 19, 1)
    # 20:00 is in quiet_start=19:30..08:30, so next is tomorrow 09:00
    assert next_occurrence_for_reminder(rem, after_19, cfg) == datetime(2026, 6, 11, 9, 0)

    assert is_in_quiet_hours(datetime(2026, 6, 10, 23, 0), "22:30", "08:30")
    assert is_in_quiet_hours(datetime(2026, 6, 10, 7, 15), "22:30", "08:30")
    assert not is_in_quiet_hours(datetime(2026, 6, 10, 12, 0), "22:30", "08:30")
    assert is_in_active_hours(datetime(2026, 6, 10, 9, 0), "09:00", "22:00")
    assert not is_in_active_hours(datetime(2026, 6, 10, 22, 1), "09:00", "22:00")


def test_one_off_bypasses_quiet_hours() -> None:
    cfg = _cfg(active_start="09:00", active_end="22:00", quiet_start="22:00", quiet_end="08:00")
    target = datetime(2026, 6, 10, 23, 45)
    rem = Reminder(
        id=3,
        kind="custom",
        title="Take tea",
        schedule=OneOffSchedule(at=target),
    )
    now = datetime(2026, 6, 10, 23, 0)
    assert next_occurrence_for_reminder(rem, now, cfg) == target


def test_weekdays_filtering() -> None:
    cfg = _cfg()
    # Monday=0 .. Friday=4
    rem = Reminder(
        id=4,
        kind="posture",
        title="Posture",
        schedule=FixedTimesSchedule(times=("10:00",), weekdays=(0, 1, 2, 3, 4)),
    )
    # 2026-06-13 is Saturday (weekday 5)
    sat = datetime(2026, 6, 13, 8, 0)
    due = next_occurrence_for_reminder(rem, sat, cfg)
    assert due == datetime(2026, 6, 15, 10, 0)  # Monday


def test_deterministic_jitter_within_bounds() -> None:
    cfg = WellnessSection(jitter_minutes=5)
    rem = Reminder(
        id=5,
        kind="water",
        title="Water",
        schedule=FixedTimesSchedule(times=("12:00",)),
    )
    base = datetime(2026, 6, 10, 12, 0)
    sec1 = deterministic_jitter_seconds(rem, base, 5)
    sec2 = deterministic_jitter_seconds(rem, base, 5)
    assert sec1 == sec2
    assert -300 <= sec1 <= 300

    due = next_occurrence_for_reminder(rem, datetime(2026, 6, 10, 11, 0), cfg)
    assert due is not None
    diff = (due - base).total_seconds()
    assert -300 <= diff <= 300


def test_snooze_backoff_and_dnd() -> None:
    cfg = _cfg()
    now = datetime(2026, 6, 10, 11, 0)
    snoozed = Reminder(
        id=6,
        kind="water",
        title="Water",
        schedule=FixedTimesSchedule(times=("14:00",)),
        snooze_until=datetime(2026, 6, 10, 11, 10),
    )
    backed_off = Reminder(
        id=7,
        kind="stretch",
        title="Stretch",
        schedule=IntervalSchedule(every_minutes=30, start_time="10:00", end_time="18:00"),
        backoff_until=datetime(2026, 6, 10, 12, 15),
    )

    due_s = next_occurrence_for_reminder(snoozed, now, cfg)
    assert due_s == datetime(2026, 6, 10, 11, 10)

    # Backoff pushes interval to 12:30 slot (first >= 12:15)
    due_b = next_occurrence_for_reminder(backed_off, now, cfg)
    assert due_b == datetime(2026, 6, 10, 12, 30)

    # DND pushes earliest next_due past 13:00
    pair = next_due([snoozed, backed_off], now, cfg, dnd_until=datetime(2026, 6, 10, 13, 0))
    assert pair is not None
    assert pair[1] == datetime(2026, 6, 10, 13, 0)


def test_dst_spring_forward_and_fall_back() -> None:
    ny = ZoneInfo("America/New_York")
    cfg = _cfg(active_start="00:00", active_end="23:59", quiet_start="00:00", quiet_end="00:00")
    rem = Reminder(
        id=8,
        kind="water",
        title="Water",
        schedule=IntervalSchedule(every_minutes=60, start_time="01:00", end_time="04:00"),
    )
    # 2026-03-08: spring forward 02:00 -> 03:00 in America/New_York
    spring_now = datetime(2026, 3, 8, 1, 30, tzinfo=ny)
    spring_due = next_occurrence_for_reminder(rem, spring_now, cfg)
    assert spring_due is not None
    assert spring_due > spring_now

    # 2026-11-01: fall back 02:00 -> 01:00 in America/New_York
    fall_now = datetime(2026, 11, 1, 0, 30, tzinfo=ny)
    fall_due = next_occurrence_for_reminder(rem, fall_now, cfg)
    assert fall_due is not None
    assert fall_due > fall_now


def test_system_clock_jump_and_catchup_staleness_limit() -> None:
    cfg = _cfg(active_start="08:00", active_end="22:00", quiet_start="22:30", quiet_end="07:30")
    water = Reminder(
        id=10,
        kind="water",
        title="Drink water",
        schedule=FixedTimesSchedule(times=("09:30", "11:00", "12:30", "14:30")),
    )
    stretch = Reminder(
        id=11,
        kind="stretch",
        title="Stretch",
        schedule=FixedTimesSchedule(times=("12:00",)),
    )

    # Sleep from 09:00 to 13:15 (>4 hours): only 11:15..13:15 (last 2 hours) should catch up -> 12:00 & 12:30, NOT 09:30 or 11:00
    last_check = datetime(2026, 6, 10, 9, 0)
    wake_now = datetime(2026, 6, 10, 13, 15)
    missed = find_missed_reminders([water, stretch], last_check, wake_now, cfg, max_age_hours=2.0)
    titles_times = [(m.reminder.title, m.due_at.strftime("%H:%M")) for m in missed]
    assert titles_times == [("Stretch", "12:00"), ("Drink water", "12:30")]

    # Clock jump backward: window_start >= now returns empty
    assert find_missed_reminders([water], wake_now, last_check, cfg) == []
    # Next due after backward jump recalculates cleanly without crashing
    assert next_occurrence_for_reminder(water, last_check, cfg) == datetime(2026, 6, 10, 9, 30)
