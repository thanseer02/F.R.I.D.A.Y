"""Rule-based natural-language reminder command parser (zero LLM calls)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from typing import Literal

ReminderAction = Literal[
    "create_interval",
    "create_fixed",
    "create_one_off",
    "list",
    "pause",
    "resume",
    "delete",
]


@dataclass(frozen=True, slots=True)
class ReminderCommand:
    """Structured command parsed from a user chat message."""

    action: ReminderAction
    title: str = ""
    category: str = "water"
    kind: str = "custom"
    every_minutes: int | None = None
    time_hhmm: str | None = None
    weekdays: tuple[int, ...] = ()
    run_at: datetime | None = None
    pause_minutes: int | None = None
    pause_until_tomorrow: bool = False
    reminder_id: int | None = None


_LIST_RE = re.compile(
    r"^(?:please\s+)?(?:list|show|view|what\s+are)\s+(?:all\s+|my\s+)?reminders?\b",
    re.IGNORECASE,
)
_RESUME_RE = re.compile(
    r"^(?:please\s+)?(?:resume|unpause|enable)\s+reminders?\b",
    re.IGNORECASE,
)
_PAUSE_TOMORROW_RE = re.compile(
    r"^(?:please\s+)?(?:pause|mute|snooze|stop)\s+reminders?\s+until\s+tomorrow\b",
    re.IGNORECASE,
)
_PAUSE_FOR_RE = re.compile(
    r"^(?:please\s+)?(?:pause|mute|snooze)\s+reminders?\s+for\s+(\d+)\s*(hours?|hrs?|h|minutes?|mins?|m)\b",
    re.IGNORECASE,
)
_DELETE_RE = re.compile(
    r"^(?:please\s+)?(?:delete|remove|cancel)\s+reminder\s*#?(\d+)\b",
    re.IGNORECASE,
)

_EVERY_RE = re.compile(
    r"\bevery\s+(\d+)\s*(minutes?|mins?|m|hours?|hrs?|h)\b",
    re.IGNORECASE,
)
_IN_RE = re.compile(
    r"\bin\s+(\d+)\s*(minutes?|mins?|m|hours?|hrs?|h)\b",
    re.IGNORECASE,
)
_AT_TIME_RE = re.compile(
    r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
    re.IGNORECASE,
)
_WEEKDAYS_RE = re.compile(r"\bevery\s+weekdays?\b|\bon\s+weekdays\b", re.IGNORECASE)
_TOMORROW_RE = re.compile(r"\btomorrow\b", re.IGNORECASE)


def _infer_category_and_kind(title: str) -> tuple[str, str]:
    low = title.lower()
    if any(w in low for w in ("water", "hydrate", "drink")):
        return "water", "water"
    if any(w in low for w in ("stretch", "stand")):
        return "stretch", "stretch"
    if any(w in low for w in ("eye", "20-20-20", "screen")):
        return "eyes", "eyes"
    if any(w in low for w in ("posture", "back", "sit")):
        return "posture", "posture"
    if any(w in low for w in ("walk", "move", "steps")):
        return "movement", "walk"
    if any(w in low for w in ("sleep", "bed", "wind down", "wind-down")):
        return "sleep", "wind_down"
    if any(w in low for w in ("breath", "breathe")):
        return "breathing", "custom"
    return "water", "custom"


def _to_minutes(amount: int, unit: str) -> int:
    return amount * 60 if unit.lower().startswith("h") else amount


def _parse_time_match(match: re.Match[str]) -> str | None:
    hour = int(match.group(1))
    minute = int(match.group(2) or "0")
    ampm = (match.group(3) or "").lower()
    if minute > 59:
        return None
    if ampm:
        if not (1 <= hour <= 12):
            return None
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
    elif hour > 23:
        return None
    return f"{hour:02d}:{minute:02d}"


def _clean_task_title(raw_body: str, patterns_to_strip: list[re.Pattern[str]]) -> str:
    text = raw_body
    for pat in patterns_to_strip:
        text = pat.sub(" ", text)
    text = re.sub(r"^\s*(?:to|about)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+(?:to|at|in|every)\s*$", "", text, flags=re.IGNORECASE)
    text = " ".join(text.split()).strip(" .,!?")
    if not text:
        return ""
    return text[0].upper() + text[1:]


def parse_reminder_command(
    message: str,
    *,
    now: datetime | None = None,
) -> ReminderCommand | None:
    """Parse reminder chat commands without an LLM, or return None if not a reminder."""
    text = " ".join(message.strip().split())
    if not text:
        return None
    stripped_punct = text.rstrip("?.! ")

    if _LIST_RE.match(stripped_punct):
        return ReminderCommand(action="list")

    if _RESUME_RE.match(stripped_punct):
        return ReminderCommand(action="resume")

    if _PAUSE_TOMORROW_RE.match(stripped_punct):
        return ReminderCommand(action="pause", pause_until_tomorrow=True)

    pause_m = _PAUSE_FOR_RE.match(stripped_punct)
    if pause_m:
        mins = _to_minutes(int(pause_m.group(1)), pause_m.group(2))
        if mins > 0:
            return ReminderCommand(action="pause", pause_minutes=mins)

    del_m = _DELETE_RE.match(stripped_punct)
    if del_m:
        return ReminderCommand(action="delete", reminder_id=int(del_m.group(1)))

    # Creation commands must clearly start with a remind/set-reminder phrasing.
    create_prefix = re.match(
        r"^(?:please\s+)?(?:remind\s+me|set\s+(?:a\s+)?reminder)\s+(.+)$",
        stripped_punct,
        re.IGNORECASE,
    )
    if not create_prefix:
        return None

    body = create_prefix.group(1).strip()
    current = now or datetime.now()

    # Guard against questions like "remind me why the sky is blue"
    if re.match(r"^(?:why|how|what|who|where|when)\b", body, re.IGNORECASE):
        return None

    every_m = _EVERY_RE.search(body)
    if every_m:
        every_mins = _to_minutes(int(every_m.group(1)), every_m.group(2))
        title = _clean_task_title(body, [_EVERY_RE, _WEEKDAYS_RE])
        if every_mins >= 1 and title:
            cat, kind = _infer_category_and_kind(title)
            return ReminderCommand(
                action="create_interval",
                title=title,
                category=cat,
                kind=kind,
                every_minutes=every_mins,
                weekdays=(0, 1, 2, 3, 4) if _WEEKDAYS_RE.search(body) else (),
            )

    in_m = _IN_RE.search(body)
    if in_m:
        delay_mins = _to_minutes(int(in_m.group(1)), in_m.group(2))
        title = _clean_task_title(body, [_IN_RE])
        if delay_mins >= 1 and title:
            cat, kind = _infer_category_and_kind(title)
            return ReminderCommand(
                action="create_one_off",
                title=title,
                category=cat,
                kind=kind,
                run_at=current + timedelta(minutes=delay_mins),
            )

    at_m = _AT_TIME_RE.search(body)
    if at_m:
        hhmm = _parse_time_match(at_m)
        if hhmm is None:
            return None
        has_tomorrow = _TOMORROW_RE.search(body) is not None
        has_weekdays = _WEEKDAYS_RE.search(body) is not None
        title = _clean_task_title(body, [_AT_TIME_RE, _TOMORROW_RE, _WEEKDAYS_RE])
        if not title:
            return None
        cat, kind = _infer_category_and_kind(title)

        if has_tomorrow:
            h, m = int(hhmm[:2]), int(hhmm[3:])
            target_day = current.date() + timedelta(days=1)
            run_at = current.replace(
                year=target_day.year,
                month=target_day.month,
                day=target_day.day,
                hour=h,
                minute=m,
                second=0,
                microsecond=0,
            )
            return ReminderCommand(
                action="create_one_off",
                title=title,
                category=cat,
                kind=kind,
                run_at=run_at,
            )

        return ReminderCommand(
            action="create_fixed",
            title=title,
            category=cat,
            kind=kind,
            time_hhmm=hhmm,
            weekdays=(0, 1, 2, 3, 4) if has_weekdays else (),
        )

    return None


def execute_reminder_command(
    cmd: ReminderCommand,
    store: Any,
    config: Any,
    *,
    now: datetime | None = None,
) -> str:
    """Apply a parsed ReminderCommand against ``store`` and return confirmation text."""
    from friday.core.reminders.models import (
        FixedTimesSchedule,
        IntervalSchedule,
        OneOffSchedule,
        Reminder,
    )

    current = now or datetime.now()

    if cmd.action == "create_interval" and cmd.every_minutes is not None:
        rem = store.add_reminder(
            Reminder(
                id=None,
                kind=cmd.kind,
                title=cmd.title,
                schedule=IntervalSchedule(
                    every_minutes=cmd.every_minutes,
                    start_time=config.active_start,
                    end_time=config.active_end,
                    weekdays=cmd.weekdays,
                ),
                enabled=True,
                category=cmd.category,
            )
        )
        return (
            f"Okay, I'll remind you to {cmd.title.lower()} every {cmd.every_minutes} minutes "
            f"between {config.active_start} and {config.active_end} (reminder #{rem.id})."
        )

    if cmd.action == "create_fixed" and cmd.time_hhmm is not None:
        rem = store.add_reminder(
            Reminder(
                id=None,
                kind=cmd.kind,
                title=cmd.title,
                schedule=FixedTimesSchedule(times=(cmd.time_hhmm,), weekdays=cmd.weekdays),
                enabled=True,
                category=cmd.category,
            )
        )
        suffix = " on weekdays" if cmd.weekdays else ""
        return (
            f"Okay, I'll remind you to {cmd.title.lower()} at {cmd.time_hhmm}{suffix} "
            f"(reminder #{rem.id})."
        )

    if cmd.action == "create_one_off" and cmd.run_at is not None:
        rem = store.add_reminder(
            Reminder(
                id=None,
                kind=cmd.kind,
                title=cmd.title,
                schedule=OneOffSchedule(at=cmd.run_at),
                enabled=True,
                category=cmd.category,
            )
        )
        return (
            f"Okay, I'll remind you to {cmd.title.lower()} at {cmd.run_at:%H:%M} "
            f"(reminder #{rem.id})."
        )

    if cmd.action == "list":
        items = store.list_reminders()
        if not items:
            return "You have no reminders configured."
        lines = ["Here are your reminders:"]
        for r in items:
            state = "ON" if r.enabled else "OFF"
            if isinstance(r.schedule, IntervalSchedule):
                desc = f"every {r.schedule.every_minutes}m ({r.schedule.start_time}-{r.schedule.end_time})"
            elif isinstance(r.schedule, FixedTimesSchedule):
                desc = f"at {', '.join(r.schedule.times)}"
            else:
                desc = f"once at {r.schedule.at:%Y-%m-%d %H:%M}"
            lines.append(f"#{r.id} [{state}] {r.title} — {desc}")
        return "\n".join(lines)

    if cmd.action == "pause":
        if cmd.pause_until_tomorrow:
            tomorrow = current.date() + timedelta(days=1)
            h, m = int(config.active_start[:2]), int(config.active_start[3:])
            until = current.replace(
                year=tomorrow.year,
                month=tomorrow.month,
                day=tomorrow.day,
                hour=h,
                minute=m,
                second=0,
                microsecond=0,
            )
        else:
            until = current + timedelta(minutes=cmd.pause_minutes or 60)
        store.set_meta("dnd_until", until.isoformat())
        return f"Reminders paused until {until:%Y-%m-%d %H:%M}."

    if cmd.action == "resume":
        store.set_meta("dnd_until", None)
        return "Reminders resumed."

    if cmd.action == "delete" and cmd.reminder_id is not None:
        deleted = store.delete_reminder(cmd.reminder_id)
        if deleted:
            return f"Deleted reminder #{cmd.reminder_id}."
        return f"No reminder found with ID #{cmd.reminder_id}."

    return "Couldn't process that reminder command."
