"""Local water, break, and wellness reminder engine."""

from __future__ import annotations

from friday.core.reminders.models import (
    DueReminder,
    FixedTimesSchedule,
    IntervalSchedule,
    OneOffSchedule,
    Reminder,
    WaterProgress,
    default_reminders,
)
from friday.core.reminders.parser import (
    ReminderCommand,
    execute_reminder_command,
    parse_reminder_command,
)
from friday.core.reminders.scheduler import (
    find_missed_reminders,
    is_in_active_hours,
    is_in_quiet_hours,
    next_due,
    next_occurrence_for_reminder,
)
from friday.core.reminders.store import ReminderStore
from friday.core.reminders.tips import TipLibrary, friendly_message_for_reminder

__all__ = [
    "DueReminder",
    "FixedTimesSchedule",
    "IntervalSchedule",
    "OneOffSchedule",
    "Reminder",
    "ReminderCommand",
    "ReminderStore",
    "TipLibrary",
    "WaterProgress",
    "default_reminders",
    "execute_reminder_command",
    "find_missed_reminders",
    "friendly_message_for_reminder",
    "is_in_active_hours",
    "is_in_quiet_hours",
    "next_due",
    "next_occurrence_for_reminder",
    "parse_reminder_command",
]
