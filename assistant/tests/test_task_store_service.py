"""Tests for TaskStore (SQLite + FTS5 + MD/JSON export) and TaskService (due reminders & recurrence)."""

from __future__ import annotations

from datetime import datetime, timedelta
import sqlite3
from pathlib import Path

from friday.core.config import TasksSection, WellnessSection
from friday.core.reminders.models import OneOffSchedule
from friday.core.reminders.store import ReminderStore
from friday.core.tasks.service import TaskService
from friday.core.tasks.store import TaskStore


def test_due_today_and_overdue_queries_and_export(tmp_path: Path) -> None:
    db_path = tmp_path / "tasks.db"
    store = TaskStore(db_path)
    try:
        fixed_now = datetime(2026, 12, 1, 14, 0)
        t_over = store.add_task("Pay electric bill", due_at=datetime(2026, 11, 30, 18, 0), now=fixed_now)
        t_over_earlier = store.add_task("Morning call", due_at=datetime(2026, 12, 1, 10, 0), now=fixed_now)
        t_today = store.add_task("Call the bank", due_at=datetime(2026, 12, 1, 17, 0), now=fixed_now)
        store.add_task("Buy desk lamp", due_at=datetime(2026, 12, 5, 9, 0), now=fixed_now)

        due_today, overdue = store.list_due_today_and_overdue(fixed_now)
        assert [t.id for t in due_today] == [t_today.id]
        assert [t.id for t in overdue] == [t_over.id, t_over_earlier.id]
        assert store.count_tasks_for_today_badge(fixed_now) == 3

        store.add_note("Bank routing note", body="Routing # 123456 for checking", tags=["finance", "bank"])
        notes = store.search_notes("bank")
        assert len(notes) == 1
        assert notes[0].title == "Bank routing note"

        md = store.export_markdown()
        assert "Pay electric bill" in md
        assert "Bank routing note" in md
        exported = store.export_json()
        assert len(exported["tasks"]) == 4
        assert len(exported["notes"]) == 1

        assert store.schema_version() == 1
        conn = sqlite3.connect(str(db_path))
        assert str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower() == "wal"
        conn.close()
    finally:
        store.close()


def test_task_service_creates_and_cleans_reminders_and_handles_recurrence(tmp_path: Path) -> None:
    fixed_now = datetime(2026, 12, 4, 8, 0)  # Friday Dec 4 08:00
    task_store = TaskStore(tmp_path / "tasks.db")
    rem_store = ReminderStore(tmp_path / "wellness.db")
    rem_store.initialize(WellnessSection())

    svc = TaskService(
        task_store,
        reminder_store=rem_store,
        config=TasksSection(enabled=True, default_list="Inbox", remind_before_minutes=5),
        clock=lambda: fixed_now,
    )
    try:
        # Task with due time creates a OneOff reminder 5 minutes before due_at in ReminderStore
        due_time = fixed_now + timedelta(minutes=30)
        t = svc.create_task("Standup check", due_at=due_time, recurrence="weekdays")
        assert t.id is not None
        assert t.reminder_id is not None

        task_rems = [r for r in rem_store.list_reminders() if r.id == t.reminder_id]
        assert len(task_rems) == 1
        assert task_rems[0].kind == "task"
        assert isinstance(task_rems[0].schedule, OneOffSchedule)
        assert task_rems[0].schedule.at == due_time - timedelta(minutes=5)

        # Snooze moves due_at and updates linked reminder
        snoozed = svc.snooze_task(t.id, minutes=15)
        assert snoozed is not None
        assert snoozed.due_at == due_time + timedelta(minutes=15)
        assert snoozed.reminder_id is not None
        assert snoozed.reminder_id != t.reminder_id  # cleanly replaced

        # Completing recurring weekday Friday task clears today's reminder and schedules Monday!
        res = svc.complete_task(t.id, done=True)
        assert res is not None
        assert res.completed_task.done is True
        assert res.next_task is not None
        assert res.next_task.due_at == datetime(2026, 12, 7, 8, 45)  # Next weekday = Monday Dec 7!
        assert res.next_task.reminder_id is not None
        assert res.all_today_done is True  # No more tasks due on Dec 4!

        # Deleting task also cleans up linked reminder
        assert svc.delete_task(res.next_task.id)
        assert not any(r.id == res.next_task.reminder_id for r in rem_store.list_reminders())
    finally:
        task_store.close()
