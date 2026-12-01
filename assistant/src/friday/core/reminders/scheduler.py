"""Pure-Python reminder scheduling, jitter, quiet hours, snooze, and catch-up."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta
import zlib

from friday.core.config import WellnessSection
from friday.core.reminders.models import (
    DueReminder,
    FixedTimesSchedule,
    IntervalSchedule,
    OneOffSchedule,
    Reminder,
)

JitterFn = Callable[[Reminder, datetime, int], int]


def parse_hhmm(hhmm: str) -> tuple[int, int]:
    """Parse 'HH:MM' into (hour, minute)."""
    parts = hhmm.strip().split(":")
    return int(parts[0]), int(parts[1])


def _minutes_of_day(dt: datetime) -> int:
    return dt.hour * 60 + dt.minute


def is_in_quiet_hours(dt: datetime, quiet_start: str, quiet_end: str) -> bool:
    """Return True if ``dt`` falls within [quiet_start, quiet_end)."""
    sh, sm = parse_hhmm(quiet_start)
    eh, em = parse_hhmm(quiet_end)
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    cur = _minutes_of_day(dt)
    if start_m == end_m:
        return False
    if start_m < end_m:
        return start_m <= cur < end_m
    return cur >= start_m or cur < end_m


def is_in_active_hours(dt: datetime, active_start: str, active_end: str) -> bool:
    """Return True if ``dt`` falls within [active_start, active_end]."""
    sh, sm = parse_hhmm(active_start)
    eh, em = parse_hhmm(active_end)
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    cur = _minutes_of_day(dt)
    if start_m == end_m:
        return True
    if start_m < end_m:
        return start_m <= cur <= end_m
    return cur >= start_m or cur <= end_m


def deterministic_jitter_seconds(
    reminder: Reminder,
    base_dt: datetime,
    jitter_minutes: int,
) -> int:
    """Stable deterministic jitter in [-jitter_minutes*60, +jitter_minutes*60]."""
    if jitter_minutes <= 0:
        return 0
    max_sec = jitter_minutes * 60
    key = f"{reminder.id or reminder.kind}:{reminder.title}:{base_dt:%Y-%m-%d %H:%M}".encode(
        "utf-8"
    )
    digest = zlib.crc32(key)
    span = 2 * max_sec + 1
    return (digest % span) - max_sec


def _make_local_dt(day: date, hour: int, minute: int, tzinfo: object) -> datetime:
    if tzinfo is None:
        return datetime(day.year, day.month, day.day, hour, minute)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=tzinfo)  # type: ignore[arg-type]


def _align_tz(dt: datetime, ref: datetime) -> datetime:
    if dt.tzinfo is None and ref.tzinfo is not None:
        return dt.replace(tzinfo=ref.tzinfo)
    if dt.tzinfo is not None and ref.tzinfo is None:
        return dt.replace(tzinfo=None)
    return dt


def _daily_base_slots(
    reminder: Reminder,
    day: date,
    config: WellnessSection,
    tzinfo: object,
) -> list[datetime]:
    sched = reminder.schedule
    if isinstance(sched, FixedTimesSchedule):
        if sched.weekdays and day.weekday() not in sched.weekdays:
            return []
        slots: list[datetime] = []
        for t_str in sched.times:
            h, m = parse_hhmm(t_str)
            slots.append(_make_local_dt(day, h, m, tzinfo))
        return slots

    if isinstance(sched, IntervalSchedule):
        if sched.weekdays and day.weekday() not in sched.weekdays:
            return []
        step = max(1, int(sched.every_minutes))
        ah_sh, ah_sm = parse_hhmm(config.active_start)
        ah_eh, ah_em = parse_hhmm(config.active_end)
        sc_sh, sc_sm = parse_hhmm(sched.start_time)
        sc_eh, sc_em = parse_hhmm(sched.end_time)

        start_m = max(ah_sh * 60 + ah_sm, sc_sh * 60 + sc_sm)
        end_m = min(ah_eh * 60 + ah_em, sc_eh * 60 + sc_em)
        if start_m > end_m:
            return []

        slots = []
        cur_m = start_m
        while cur_m <= end_m:
            slots.append(_make_local_dt(day, cur_m // 60, cur_m % 60, tzinfo))
            cur_m += step
        return slots

    return []


def _apply_jitter(
    reminder: Reminder,
    base_dt: datetime,
    config: WellnessSection,
    jitter_fn: JitterFn | None,
) -> datetime:
    if config.jitter_minutes <= 0:
        return base_dt
    fn = jitter_fn or deterministic_jitter_seconds
    offset = int(fn(reminder, base_dt, config.jitter_minutes))
    max_sec = config.jitter_minutes * 60
    offset = max(-max_sec, min(max_sec, offset))
    # Shift via timestamp when tz-aware so DST spring-forward / fall-back stays accurate.
    if base_dt.tzinfo is not None:
        return datetime.fromtimestamp(base_dt.timestamp() + offset, tz=base_dt.tzinfo)
    return base_dt + timedelta(seconds=offset)


def _is_blocked_by_hours(dt: datetime, reminder: Reminder, config: WellnessSection) -> bool:
    if isinstance(reminder.schedule, OneOffSchedule):
        return False
    if is_in_quiet_hours(dt, config.quiet_start, config.quiet_end):
        return True
    if not is_in_active_hours(dt, config.active_start, config.active_end):
        return True
    return False


def next_occurrence_for_reminder(
    reminder: Reminder,
    now: datetime,
    config: WellnessSection,
    *,
    dnd_until: datetime | None = None,
    jitter_fn: JitterFn | None = None,
) -> datetime | None:
    """Return the next due datetime for ``reminder`` at or after ``now``."""
    if not reminder.enabled:
        return None

    eff_now = now
    if dnd_until is not None:
        dnd_aligned = _align_tz(dnd_until, now)
        if dnd_aligned > eff_now:
            eff_now = dnd_aligned
    if reminder.backoff_until is not None:
        bo_aligned = _align_tz(reminder.backoff_until, now)
        if bo_aligned > eff_now:
            eff_now = bo_aligned

    if reminder.snooze_until is not None:
        snooze_dt = _align_tz(reminder.snooze_until, now)
        if snooze_dt >= now:
            if dnd_until is not None:
                dnd_aligned = _align_tz(dnd_until, now)
                if snooze_dt < dnd_aligned:
                    snooze_dt = dnd_aligned
            return snooze_dt

    sched = reminder.schedule
    if isinstance(sched, OneOffSchedule):
        target = _align_tz(sched.at, now)
        if reminder.last_fired_at is not None:
            fired = _align_tz(reminder.last_fired_at, now)
            if fired >= target:
                return None
        if target < eff_now:
            return None
        return target

    candidates: list[datetime] = []
    start_day = eff_now.date() - timedelta(days=1)
    for offset in range(9):
        day = start_day + timedelta(days=offset)
        for base_dt in _daily_base_slots(reminder, day, config, now.tzinfo):
            cand = _apply_jitter(reminder, base_dt, config, jitter_fn)
            if _is_blocked_by_hours(cand, reminder, config):
                continue
            if cand < eff_now:
                continue
            if reminder.last_fired_at is not None:
                fired = _align_tz(reminder.last_fired_at, now)
                if abs((cand - fired).total_seconds()) < 1.0 or fired >= cand:
                    continue
            candidates.append(cand)
        if candidates:
            break

    if not candidates:
        return None
    return min(candidates, key=lambda dt: dt.timestamp())


def next_due(
    reminders: Sequence[Reminder],
    now: datetime,
    config: WellnessSection,
    *,
    dnd_until: datetime | None = None,
    jitter_fn: JitterFn | None = None,
) -> tuple[Reminder, datetime] | None:
    """Return the earliest ``(reminder, due_at)`` across all enabled reminders."""
    if not config.enabled:
        return None

    earliest: tuple[Reminder, datetime] | None = None
    for reminder in reminders:
        due = next_occurrence_for_reminder(
            reminder,
            now,
            config,
            dnd_until=dnd_until,
            jitter_fn=jitter_fn,
        )
        if due is None:
            continue
        if earliest is None or due.timestamp() < earliest[1].timestamp():
            earliest = (reminder, due)
    return earliest


def find_missed_reminders(
    reminders: Sequence[Reminder],
    last_check: datetime,
    now: datetime,
    config: WellnessSection,
    *,
    max_age_hours: float = 2.0,
    dnd_until: datetime | None = None,
    jitter_fn: JitterFn | None = None,
) -> list[DueReminder]:
    """Find due reminders missed between ``last_check`` and ``now`` (capped at 2 hours)."""
    if not config.enabled:
        return []

    staleness_floor = now - timedelta(hours=max_age_hours)
    last_aligned = _align_tz(last_check, now)
    window_start = max(last_aligned, staleness_floor)
    if window_start >= now:
        return []

    dnd_aligned = _align_tz(dnd_until, now) if dnd_until is not None else None
    missed: list[DueReminder] = []

    for reminder in reminders:
        if not reminder.enabled:
            continue

        if reminder.snooze_until is not None:
            snooze_dt = _align_tz(reminder.snooze_until, now)
            if window_start < snooze_dt <= now:
                if dnd_aligned is None or snooze_dt >= dnd_aligned:
                    if reminder.last_fired_at is None or _align_tz(reminder.last_fired_at, now) < snooze_dt:
                        missed.append(DueReminder(reminder=reminder, due_at=snooze_dt))
            continue

        sched = reminder.schedule
        if isinstance(sched, OneOffSchedule):
            target = _align_tz(sched.at, now)
            if window_start < target <= now:
                if dnd_aligned is None or target >= dnd_aligned:
                    if reminder.last_fired_at is None or _align_tz(reminder.last_fired_at, now) < target:
                        missed.append(DueReminder(reminder=reminder, due_at=target))
            continue

        for offset in (-1, 0):
            day = now.date() + timedelta(days=offset)
            for base_dt in _daily_base_slots(reminder, day, config, now.tzinfo):
                cand = _apply_jitter(reminder, base_dt, config, jitter_fn)
                if not (window_start < cand <= now):
                    continue
                if _is_blocked_by_hours(cand, reminder, config):
                    continue
                if dnd_aligned is not None and cand < dnd_aligned:
                    continue
                if reminder.backoff_until is not None and cand < _align_tz(reminder.backoff_until, now):
                    continue
                if reminder.last_fired_at is not None and _align_tz(reminder.last_fired_at, now) >= cand:
                    continue
                missed.append(DueReminder(reminder=reminder, due_at=cand))

    missed.sort(key=lambda item: item.due_at.timestamp())
    return missed
