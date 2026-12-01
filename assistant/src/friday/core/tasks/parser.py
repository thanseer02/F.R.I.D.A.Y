"""Rule-based natural-language parser for tasks, notes, relative dates, and recurrences."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import re

from friday.core.tasks.models import TaskNoteCommand

_WEEKDAYS: dict[str, int] = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

_WEEKDAY_PATTERN = "|".join(sorted(_WEEKDAYS.keys(), key=len, reverse=True))

_IN_REL_RE = re.compile(
    r"\bin\s+(\d+)\s*(minutes?|mins?|m|hours?|hrs?|h|days?|d)\b",
    re.IGNORECASE,
)
_EVERY_WEEKDAY_RE = re.compile(r"\bevery\s+weekdays?\b", re.IGNORECASE)
_EVERY_DAILY_RE = re.compile(r"\b(?:every\s+day|daily)\b", re.IGNORECASE)
_EVERY_NAMED_DAY_RE = re.compile(rf"\bevery\s+({_WEEKDAY_PATTERN})\b", re.IGNORECASE)
_NEXT_WEEKDAY_RE = re.compile(rf"\b(?:(next|this|on)\s+)?({_WEEKDAY_PATTERN})\b", re.IGNORECASE)
_TOMORROW_RE = re.compile(r"\b(?:tomorrow|tmrw)\b", re.IGNORECASE)
_TODAY_RE = re.compile(r"\btoday\b", re.IGNORECASE)
_TONIGHT_RE = re.compile(r"\btonight\b", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_CLOCK_RE = re.compile(
    r"(?:\bat\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b(?:at\s+)(\d{1,2}):(\d{2})\b",
    re.IGNORECASE,
)

# Command patterns
_SHOW_TASKS_RE = re.compile(
    r"^(?:please\s+)?(?:show|list|view|display|what\s+are)\s+(?:all\s+|my\s+|open\s+)?(?:to-?dos?|tasks?|todo\s+list)\b(?:\s+in\s+(?P<list>[A-Za-z0-9 _-]+?))?[?.!]*$",
    re.IGNORECASE,
)
_MY_LIST_RE = re.compile(r"^(?:my\s+)?(?:to-?do|tasks?)\s+list[?.!]*$", re.IGNORECASE)
_DUE_TODAY_RE = re.compile(
    r"^(?:what(?:'s|\s+is|\s+are)?\s+due\s+today|(?:(?:show|list)\s+(?:my\s+)?)?tasks?\s+(?:due\s+)?today|due\s+today)[?.!]*$",
    re.IGNORECASE,
)
_OVERDUE_RE = re.compile(
    r"^(?:what(?:'s|\s+is|\s+are)?\s+overdue|(?:show|list)\s+(?:my\s+)?overdue\s+tasks?|overdue\s+tasks?)[?.!]*$",
    re.IGNORECASE,
)
_COMPLETE_TASK_RE = re.compile(
    r"^(?:please\s+)?(?:(?:mark|check\s+off|tick|complete|finish|done)\s+(?:task\s+)?#?(\d+)(?:\s+(?:as\s+)?done)?|done\s+(?:with\s+)?task\s+#?(\d+))[!. ]*$",
    re.IGNORECASE,
)
_DELETE_TASK_RE = re.compile(
    r"^(?:please\s+)?(?:delete|remove)\s+(?:task|to-?do)\s*#?(\d+)[!. ]*$",
    re.IGNORECASE,
)
_SNOOZE_TASK_RE = re.compile(
    r"^(?:please\s+)?snooze\s+task\s*#?(\d+)(?:\s+for\s+(\d+)\s*(minutes?|mins?|m|hours?|hrs?|h))?[!. ]*$",
    re.IGNORECASE,
)
_RESCHEDULE_TASK_RE = re.compile(
    r"^(?:please\s+)?(?:reschedule|move)\s+task\s*#?(\d+)\s+(?:to|for)\s+(.+)$",
    re.IGNORECASE,
)
_ADD_TO_LIST_RE = re.compile(
    r"^(?:please\s+)?add\s+(.+?)\s+to\s+(?:my\s+|the\s+)?(?:(?P<list>[A-Za-z][A-Za-z0-9 _-]{0,24}?)\s+)?(?:to-?do\s+)?list[.!]*$",
    re.IGNORECASE,
)
_PREFIX_TASK_RE = re.compile(
    r"^(?:(?:to-?do|task)(?:\s*:\s*|\s+(?!is\b|are\b|was\b|means\b))|add\s+(?:a\s+)?(?:task|to-?do)\s*(?::\s*|\s+to\s+|\s+))(.+)$",
    re.IGNORECASE,
)

_ADD_NOTE_RE = re.compile(
    r"^(?:(?:note)\s*:\s*|(?:please\s+)?(?:add|take|save|create)\s+(?:a\s+)?note(?:\s*:\s*|\s+(?:about|that)\s+|\s+))(.+)$",
    re.IGNORECASE,
)
_LIST_NOTES_RE = re.compile(
    r"^(?:please\s+)?(?:show|list|view)\s+(?:all\s+|my\s+)?notes?[?.!]*$",
    re.IGNORECASE,
)
_SEARCH_NOTES_RE = re.compile(
    r"^(?:please\s+)?(?:search|find|lookup|look\s+up)\s+(?:my\s+)?notes?(?:\s+(?:for|about|on))?\s+(.+?)[?.!]*$",
    re.IGNORECASE,
)
_DELETE_NOTE_RE = re.compile(
    r"^(?:please\s+)?(?:delete|remove)\s+note\s*#?(\d+)[!. ]*$",
    re.IGNORECASE,
)
_SUMMARIZE_NOTES_RE = re.compile(
    r"^(?:please\s+)?summarize\s+(?:my\s+)?notes?(?:\s+(?:about|on|for)\s+(.+?))?[?.!]*$",
    re.IGNORECASE,
)

_HIGH_PRIO_RE = re.compile(r"(?:\bhigh\s+priority\b|!high\b|\burgent\b)", re.IGNORECASE)
_LOW_PRIO_RE = re.compile(r"(?:\blow\s+priority\b|!low\b)", re.IGNORECASE)
_TAG_RE = re.compile(r"#([A-Za-z0-9_-]{2,})")


def _wall_datetime(day: date, clock: time, tz: object) -> datetime:
    if tz is None:
        return datetime(day.year, day.month, day.day, clock.hour, clock.minute)
    return datetime(day.year, day.month, day.day, clock.hour, clock.minute, tzinfo=tz)  # type: ignore[arg-type]


def next_recurrence_due(current_due: datetime, recurrence: str) -> datetime | None:
    """Compute next due datetime for simple rules: daily, weekdays, weekly:<0..6>."""
    rule = recurrence.strip().lower()
    if not rule:
        return None
    tz = current_due.tzinfo
    clock = time(current_due.hour, current_due.minute)
    if rule == "daily":
        return _wall_datetime(current_due.date() + timedelta(days=1), clock, tz)
    if rule == "weekdays":
        next_day = current_due.date() + timedelta(days=1)
        while next_day.weekday() >= 5:
            next_day += timedelta(days=1)
        return _wall_datetime(next_day, clock, tz)
    if rule.startswith("weekly:"):
        try:
            target_wd = int(rule.split(":", 1)[1]) % 7
        except ValueError:
            return None
        delta_days = (target_wd - current_due.weekday()) % 7 or 7
        return _wall_datetime(current_due.date() + timedelta(days=delta_days), clock, tz)
    return None


def parse_relative_datetime(
    text: str,
    *,
    now: datetime | None = None,
) -> tuple[datetime | None, str, str]:
    """Parse due datetime and recurrence from natural phrasing, returning ``(due_at, recurrence, remainder)``."""
    ref = now or datetime.now()
    tz = ref.tzinfo
    working = text
    recurrence = ""

    # 1. Recurrence tags
    if _EVERY_WEEKDAY_RE.search(working):
        recurrence = "weekdays"
        working = _EVERY_WEEKDAY_RE.sub("", working)
    elif _EVERY_DAILY_RE.search(working):
        recurrence = "daily"
        working = _EVERY_DAILY_RE.sub("", working)
    else:
        m_every_day = _EVERY_NAMED_DAY_RE.search(working)
        if m_every_day:
            wd = _WEEKDAYS[m_every_day.group(1).lower()]
            recurrence = f"weekly:{wd}"
            working = working[: m_every_day.start()] + working[m_every_day.end() :]

    # 2. Extract clock time if present
    explicit_clock: time | None = None
    m_clock = _CLOCK_RE.search(working)
    if m_clock:
        if m_clock.group(1) is not None:
            hour = int(m_clock.group(1))
            minute = int(m_clock.group(2) or 0)
            ampm = m_clock.group(3).lower()
            if ampm == "pm" and hour != 12:
                hour += 12
            elif ampm == "am" and hour == 12:
                hour = 0
        else:
            hour = int(m_clock.group(4))
            minute = int(m_clock.group(5))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            explicit_clock = time(hour, minute)
            working = working[: m_clock.start()] + working[m_clock.end() :]

    # 3. Relative offset ("in 2 hours", "in 30 minutes", "in 3 days")
    m_rel = _IN_REL_RE.search(working)
    if m_rel:
        amount = int(m_rel.group(1))
        unit = m_rel.group(2).lower()
        working = working[: m_rel.start()] + working[m_rel.end() :]
        if unit.startswith("d"):
            target_day = ref.date() + timedelta(days=amount)
            clock = explicit_clock or time(ref.hour, ref.minute)
            due_at = _wall_datetime(target_day, clock, tz)
        else:
            delta = timedelta(hours=amount) if unit.startswith("h") else timedelta(minutes=amount)
            if tz is not None:
                due_at = (ref.astimezone(timezone.utc) + delta).astimezone(tz).replace(second=0, microsecond=0)
            else:
                due_at = (ref + delta).replace(second=0, microsecond=0)
        return due_at, recurrence, " ".join(working.split())

    # 4. Calendar date cues
    target_day: date | None = None
    default_clock = time(9, 0)

    m_iso = _ISO_DATE_RE.search(working)
    if m_iso:
        try:
            target_day = date.fromisoformat(m_iso.group(1))
            working = working[: m_iso.start()] + working[m_iso.end() :]
        except ValueError:
            target_day = None

    if target_day is None and _TOMORROW_RE.search(working):
        target_day = ref.date() + timedelta(days=1)
        working = _TOMORROW_RE.sub("", working)
    elif target_day is None and _TONIGHT_RE.search(working):
        target_day = ref.date()
        default_clock = time(20, 0)
        working = _TONIGHT_RE.sub("", working)
    elif target_day is None and _TODAY_RE.search(working):
        target_day = ref.date()
        default_clock = time(17, 0) if ref.hour < 17 else time(20, 0)
        working = _TODAY_RE.sub("", working)
    elif target_day is None:
        m_wd = _NEXT_WEEKDAY_RE.search(working)
        if m_wd:
            modifier = (m_wd.group(1) or "").lower()
            wd = _WEEKDAYS[m_wd.group(2).lower()]
            diff = (wd - ref.weekday()) % 7
            if modifier == "next" or diff == 0:
                diff = diff or 7
            target_day = ref.date() + timedelta(days=diff)
            working = working[: m_wd.start()] + working[m_wd.end() :]

    if target_day is not None:
        clock = explicit_clock or default_clock
        return _wall_datetime(target_day, clock, tz), recurrence, " ".join(working.split())

    if recurrence:
        clock = explicit_clock or time(9, 0)
        if recurrence == "weekdays":
            d = ref.date()
            if d.weekday() >= 5 or _wall_datetime(d, clock, tz) <= ref:
                d += timedelta(days=1)
                while d.weekday() >= 5:
                    d += timedelta(days=1)
            return _wall_datetime(d, clock, tz), recurrence, " ".join(working.split())
        if recurrence == "daily":
            d = ref.date()
            if _wall_datetime(d, clock, tz) <= ref:
                d += timedelta(days=1)
            return _wall_datetime(d, clock, tz), recurrence, " ".join(working.split())
        if recurrence.startswith("weekly:"):
            target_wd = int(recurrence.split(":", 1)[1])
            diff = (target_wd - ref.weekday()) % 7
            candidate = _wall_datetime(ref.date() + timedelta(days=diff), clock, tz)
            if candidate <= ref:
                candidate = _wall_datetime(ref.date() + timedelta(days=(diff or 7)), clock, tz)
            return candidate, recurrence, " ".join(working.split())

    if explicit_clock is not None:
        d = ref.date()
        candidate = _wall_datetime(d, explicit_clock, tz)
        if candidate <= ref:
            candidate = _wall_datetime(d + timedelta(days=1), explicit_clock, tz)
        return candidate, "", " ".join(working.split())

    return None, "", " ".join(working.split())


def _extract_priority(text: str) -> tuple[int, str]:
    if _HIGH_PRIO_RE.search(text):
        return 1, " ".join(_HIGH_PRIO_RE.sub("", text).split())
    if _LOW_PRIO_RE.search(text):
        return 3, " ".join(_LOW_PRIO_RE.sub("", text).split())
    return 2, text


def parse_note_summarize_request(text: str) -> str | None:
    """Return topic string ('' for all) if user explicitly asks to summarize notes."""
    stripped = text.strip()
    m = _SUMMARIZE_NOTES_RE.match(stripped)
    if not m:
        return None
    return (m.group(1) or "").strip()


def _parse_note_content(raw: str) -> tuple[str, str, tuple[str, ...]]:
    tags = tuple(dict.fromkeys(t.lower() for t in _TAG_RE.findall(raw)))
    without_tags = " ".join(_TAG_RE.sub("", raw).split())
    if "\n" in without_tags:
        first, rest = without_tags.split("\n", 1)
        return first.strip(), rest.strip(), tags
    if " - " in without_tags:
        first, rest = without_tags.split(" - ", 1)
        return first.strip(), rest.strip(), tags
    if ": " in without_tags:
        first, rest = without_tags.split(": ", 1)
        return first.strip(), rest.strip(), tags
    words = without_tags.split()
    title = " ".join(words[:6]) if len(words) > 6 else without_tags
    return title.strip(), without_tags.strip(), tags


def parse_task_note_command(
    text: str,
    *,
    now: datetime | None = None,
) -> TaskNoteCommand | None:
    """Parse natural task/note commands cleanly without false positives on normal questions."""
    stripped = text.strip()
    if not stripped:
        return None

    # Exclude informational questions about tasks/notes unless explicitly summarizing/querying
    low = stripped.lower()
    if low.startswith(("what does ", "how do i ", "can you explain ", "why does ", "explain ")):
        return None

    if _DUE_TODAY_RE.match(stripped):
        return TaskNoteCommand(action="due_today")
    if _OVERDUE_RE.match(stripped):
        return TaskNoteCommand(action="overdue_tasks")
    if _MY_LIST_RE.match(stripped):
        return TaskNoteCommand(action="list_tasks")
    m_show_tasks = _SHOW_TASKS_RE.match(stripped)
    if m_show_tasks:
        return TaskNoteCommand(
            action="list_tasks",
            list_name=(m_show_tasks.group("list") or "").strip(),
        )

    m_comp = _COMPLETE_TASK_RE.match(stripped)
    if m_comp:
        tid = int(m_comp.group(1) or m_comp.group(2))
        return TaskNoteCommand(action="complete_task", target_id=tid)

    m_del_t = _DELETE_TASK_RE.match(stripped)
    if m_del_t:
        return TaskNoteCommand(action="delete_task", target_id=int(m_del_t.group(1)))

    m_snz = _SNOOZE_TASK_RE.match(stripped)
    if m_snz:
        tid = int(m_snz.group(1))
        mins: int | None = None
        if m_snz.group(2):
            amt = int(m_snz.group(2))
            unit = m_snz.group(3).lower()
            mins = amt * 60 if unit.startswith("h") else amt
        return TaskNoteCommand(action="snooze_task", target_id=tid, snooze_minutes=mins)

    m_res = _RESCHEDULE_TASK_RE.match(stripped)
    if m_res:
        tid = int(m_res.group(1))
        due_at, recurrence, _ = parse_relative_datetime(m_res.group(2), now=now)
        if due_at is not None:
            return TaskNoteCommand(
                action="reschedule_task",
                target_id=tid,
                due_at=due_at,
                recurrence=recurrence,
            )

    if _LIST_NOTES_RE.match(stripped):
        return TaskNoteCommand(action="list_notes")

    m_del_n = _DELETE_NOTE_RE.match(stripped)
    if m_del_n:
        return TaskNoteCommand(action="delete_note", target_id=int(m_del_n.group(1)))

    m_search_n = _SEARCH_NOTES_RE.match(stripped)
    if m_search_n:
        return TaskNoteCommand(action="search_notes", query=m_search_n.group(1).strip())

    m_note = _ADD_NOTE_RE.match(stripped)
    if m_note:
        raw_note = m_note.group(1).strip()
        if raw_note:
            title, body, tags = _parse_note_content(raw_note)
            if title:
                return TaskNoteCommand(action="add_note", title=title, body=body, tags=tags)

    m_list_add = _ADD_TO_LIST_RE.match(stripped)
    if m_list_add:
        raw_body = m_list_add.group(1).strip()
        list_name = (m_list_add.group("list") or "").strip()
        if list_name.lower() in {"todo", "to-do"}:
            list_name = ""
        prio, raw_body = _extract_priority(raw_body)
        due_at, recurrence, clean_title = parse_relative_datetime(raw_body, now=now)
        clean_title = clean_title.strip(" ,.;:-") or raw_body
        return TaskNoteCommand(
            action="add_task",
            title=clean_title,
            due_at=due_at,
            priority=prio,
            list_name=list_name,
            recurrence=recurrence,
        )

    m_prefix_task = _PREFIX_TASK_RE.match(stripped)
    if m_prefix_task:
        raw_body = m_prefix_task.group(1).strip()
        prio, raw_body = _extract_priority(raw_body)
        due_at, recurrence, clean_title = parse_relative_datetime(raw_body, now=now)
        clean_title = clean_title.strip(" ,.;:-") or raw_body
        if clean_title:
            return TaskNoteCommand(
                action="add_task",
                title=clean_title,
                due_at=due_at,
                priority=prio,
                recurrence=recurrence,
            )

    return None
