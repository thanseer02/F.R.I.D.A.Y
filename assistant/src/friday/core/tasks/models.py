"""Data models for local tasks, notes, and parsed natural-language commands."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal


@dataclass(slots=True)
class Task:
    """Single to-do item persisted in SQLite."""

    id: int | None
    title: str
    done: bool = False
    due_at: datetime | None = None
    priority: int = 2  # 1=high, 2=normal, 3=low
    list_name: str = "Inbox"
    created_at: datetime | None = None
    completed_at: datetime | None = None
    recurrence: str = ""  # "", "daily", "weekdays", "weekly:0".."weekly:6"
    reminder_id: int | None = None


@dataclass(slots=True)
class Note:
    """Single Markdown/text note indexed via SQLite FTS5."""

    id: int | None
    title: str
    body: str = ""
    tags: list[str] = field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


TaskNoteAction = Literal[
    "add_task",
    "list_tasks",
    "due_today",
    "overdue_tasks",
    "complete_task",
    "snooze_task",
    "reschedule_task",
    "delete_task",
    "add_note",
    "list_notes",
    "search_notes",
    "delete_note",
]


@dataclass(frozen=True, slots=True)
class TaskNoteCommand:
    """Structured rule-based command parsed from chat."""

    action: TaskNoteAction
    title: str = ""
    body: str = ""
    tags: tuple[str, ...] = ()
    list_name: str = ""
    priority: int = 2
    due_at: datetime | None = None
    recurrence: str = ""
    target_id: int | None = None
    query: str = ""
    snooze_minutes: int | None = None
