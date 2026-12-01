"""Data models and default wellness schedule definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Union

from friday.core.config import WellnessSection


@dataclass(frozen=True, slots=True)
class IntervalSchedule:
    """Repeat every N minutes within [start_time, end_time] on optional weekdays."""

    every_minutes: int
    start_time: str = "09:00"
    end_time: str = "22:00"
    weekdays: tuple[int, ...] = ()  # 0=Mon .. 6=Sun; empty means every day


@dataclass(frozen=True, slots=True)
class FixedTimesSchedule:
    """Trigger at explicit HH:MM times on optional weekdays."""

    times: tuple[str, ...]
    weekdays: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class OneOffSchedule:
    """Trigger once at an explicit datetime (bypasses quiet hours)."""

    at: datetime


Schedule = Union[IntervalSchedule, FixedTimesSchedule, OneOffSchedule]


@dataclass
class Reminder:
    """Single configured water, break, or custom user reminder."""

    id: int | None
    kind: str
    title: str
    schedule: Schedule
    enabled: bool = True
    category: str = "water"
    snooze_until: datetime | None = None
    backoff_until: datetime | None = None
    consecutive_skips: int = 0
    last_skip_date: str | None = None
    last_fired_at: datetime | None = None
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DueReminder:
    """Scheduled occurrence pair produced by scheduler queries."""

    reminder: Reminder
    due_at: datetime


@dataclass(frozen=True, slots=True)
class WaterProgress:
    """Daily water log summary."""

    date: str
    glasses: int
    goal: int


def default_reminders(config: WellnessSection) -> list[Reminder]:
    """Build the default wellness reminder set matching user configuration."""
    return [
        Reminder(
            id=None,
            kind="water",
            title="Time for a glass of water",
            schedule=FixedTimesSchedule(
                times=("09:30", "11:00", "12:30", "14:30", "16:00", "17:30", "19:30")
            ),
            enabled=True,
            category="water",
        ),
        Reminder(
            id=None,
            kind="stretch",
            title="Stand up and stretch",
            schedule=IntervalSchedule(
                every_minutes=60,
                start_time="10:00",
                end_time="18:00",
            ),
            enabled=True,
            category="stretch",
        ),
        Reminder(
            id=None,
            kind="eyes",
            title="20-20-20 eye rest",
            schedule=IntervalSchedule(
                every_minutes=20,
                start_time=config.active_start,
                end_time=config.active_end,
            ),
            enabled=config.eye_rest,
            category="eyes",
        ),
        Reminder(
            id=None,
            kind="posture",
            title="Posture check",
            schedule=FixedTimesSchedule(times=("11:30", "15:30")),
            enabled=True,
            category="posture",
        ),
        Reminder(
            id=None,
            kind="walk",
            title="Take a short walk",
            schedule=FixedTimesSchedule(times=("15:00",)),
            enabled=True,
            category="movement",
        ),
        Reminder(
            id=None,
            kind="wind_down",
            title="Wind-down: screens off and relax",
            schedule=FixedTimesSchedule(times=("22:00",)),
            enabled=True,
            category="sleep",
        ),
        Reminder(
            id=None,
            kind="summary",
            title="Daily water summary",
            schedule=FixedTimesSchedule(times=("21:00",)),
            enabled=config.daily_summary,
            category="water",
        ),
    ]
