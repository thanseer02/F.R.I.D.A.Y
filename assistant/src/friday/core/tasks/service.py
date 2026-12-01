"""Service coordinating local tasks/notes, reminder scheduling, recurrence, and chat formatting."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from friday.core.address import AddressBook
from friday.core.config import TasksSection
from friday.core.reminders.models import OneOffSchedule, Reminder
from friday.core.reminders.store import ReminderStore
from friday.core.tasks.models import Note, Task, TaskNoteCommand
from friday.core.tasks.parser import next_recurrence_due
from friday.core.tasks.store import TaskStore


@dataclass(frozen=True, slots=True)
class TaskCompletionResult:
    """Outcome returned when a task is completed or toggled."""

    completed_task: Task
    next_task: Task | None = None
    all_today_done: bool = False


class TaskService:
    """Bridges ``TaskStore`` CRUD & recurrence with the single ``ReminderStore`` scheduler."""

    def __init__(
        self,
        store: TaskStore,
        *,
        reminder_store: ReminderStore | None = None,
        config: TasksSection | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.reminder_store = reminder_store
        self.config = config or TasksSection()
        self._clock = clock or datetime.now

    def _schedule_reminder_for_task(self, title: str, due_at: datetime) -> int | None:
        if self.reminder_store is None or not self.config.enabled:
            return None
        remind_before = max(0, int(self.config.remind_before_minutes))
        fire_at = (due_at - timedelta(minutes=remind_before)).replace(microsecond=0)
        rem = self.reminder_store.add_reminder(
            Reminder(
                id=None,
                kind="task",
                title=title,
                schedule=OneOffSchedule(at=fire_at),
                enabled=True,
                category="task",
            )
        )
        return rem.id

    def _clear_task_reminder(self, reminder_id: int | None) -> None:
        if self.reminder_store is None or reminder_id is None:
            return
        self.reminder_store.delete_reminder(reminder_id)

    def create_task(
        self,
        title: str,
        *,
        due_at: datetime | None = None,
        priority: int = 2,
        list_name: str = "",
        recurrence: str = "",
    ) -> Task:
        now = self._clock()
        lst = list_name.strip() or self.config.default_list or "Inbox"
        reminder_id = (
            self._schedule_reminder_for_task(title, due_at) if due_at is not None else None
        )
        return self.store.add_task(
            title,
            due_at=due_at,
            priority=priority,
            list_name=lst,
            recurrence=recurrence,
            reminder_id=reminder_id,
            now=now,
        )

    def complete_task(self, task_id: int, *, done: bool = True) -> TaskCompletionResult | None:
        task = self.store.get_task(task_id)
        if task is None:
            return None

        now = self._clock()
        if not done:
            task.done = False
            task.completed_at = None
            if task.due_at is not None and task.reminder_id is None:
                task.reminder_id = self._schedule_reminder_for_task(task.title, task.due_at)
            self.store.update_task(task)
            return TaskCompletionResult(completed_task=task, next_task=None, all_today_done=False)

        had_due_today = task.due_at is not None and task.due_at.date() <= now.date()
        self._clear_task_reminder(task.reminder_id)
        task.reminder_id = None
        task.done = True
        task.completed_at = now
        self.store.update_task(task)

        next_task: Task | None = None
        if task.recurrence:
            base_due = task.due_at or now
            next_due_at = next_recurrence_due(base_due, task.recurrence)
            if next_due_at is not None:
                next_task = self.create_task(
                    task.title,
                    due_at=next_due_at,
                    priority=task.priority,
                    list_name=task.list_name,
                    recurrence=task.recurrence,
                )

        all_today_done = had_due_today and not self.store.has_open_tasks_for_day(now.date())
        return TaskCompletionResult(
            completed_task=task,
            next_task=next_task,
            all_today_done=all_today_done,
        )

    def complete_by_reminder_id(self, reminder_id: int) -> TaskCompletionResult | None:
        task = self.store.get_task_by_reminder_id(reminder_id)
        if task is None or task.id is None:
            return None
        return self.complete_task(task.id, done=True)

    def snooze_task(self, task_id: int, *, minutes: int = 10) -> Task | None:
        task = self.store.get_task(task_id)
        if task is None or task.done:
            return None
        now = self._clock()
        base = task.due_at if task.due_at is not None and task.due_at > now else now
        new_due = (base + timedelta(minutes=max(1, int(minutes)))).replace(microsecond=0)
        return self.reschedule_task(task_id, new_due)

    def snooze_by_reminder_id(self, reminder_id: int, *, minutes: int = 10) -> Task | None:
        task = self.store.get_task_by_reminder_id(reminder_id)
        if task is None or task.id is None:
            return None
        now = self._clock()
        base = task.due_at if task.due_at is not None and task.due_at > now else now
        task.due_at = (base + timedelta(minutes=max(1, int(minutes)))).replace(microsecond=0)
        self.store.update_task(task)
        return task

    def reschedule_task(
        self,
        task_id: int,
        due_at: datetime | None,
        *,
        recurrence: str | None = None,
    ) -> Task | None:
        task = self.store.get_task(task_id)
        if task is None:
            return None
        self._clear_task_reminder(task.reminder_id)
        task.due_at = due_at.replace(microsecond=0) if due_at is not None else None
        if recurrence is not None:
            task.recurrence = recurrence
        task.reminder_id = (
            self._schedule_reminder_for_task(task.title, task.due_at)
            if (task.due_at is not None and not task.done)
            else None
        )
        self.store.update_task(task)
        return task

    def delete_task(self, task_id: int) -> bool:
        task = self.store.get_task(task_id)
        if task is None:
            return False
        self._clear_task_reminder(task.reminder_id)
        return self.store.delete_task(task_id)

    def execute_command(
        self,
        cmd: TaskNoteCommand,
        *,
        address_book: AddressBook | None = None,
    ) -> tuple[str, dict[str, object]]:
        """Execute a rule-based task/note command and return ``(reply, metadata)``."""
        now = self._clock()
        meta: dict[str, object] = {
            "action": cmd.action,
            "tasks_modified": False,
            "notes_modified": False,
            "task_completed": False,
            "all_today_done": False,
            "reminder_changed": False,
        }

        if cmd.action == "add_task":
            task = self.create_task(
                cmd.title,
                due_at=cmd.due_at,
                priority=cmd.priority,
                list_name=cmd.list_name,
                recurrence=cmd.recurrence,
            )
            meta["tasks_modified"] = True
            meta["reminder_changed"] = task.reminder_id is not None
            due_part = (
                f" (due {task.due_at.strftime('%b %d %H:%M')})" if task.due_at is not None else ""
            )
            rep_part = f" [{task.recurrence}]" if task.recurrence else ""
            msg = f"Added task #{task.id}: {task.title}{due_part}{rep_part} to {task.list_name}."
            return self._with_address(msg, address_book), meta

        if cmd.action == "list_tasks":
            tasks = self.store.list_tasks(include_done=False, list_name=cmd.list_name)
            if not tasks:
                scope = f" in {cmd.list_name}" if cmd.list_name else ""
                return self._with_address(f"No open tasks{scope}.", address_book), meta
            lines = ["Open tasks:"]
            for t in tasks[:15]:
                due_s = f" — due {t.due_at.strftime('%b %d %H:%M')}" if t.due_at else ""
                lines.append(f"- #{t.id} {t.title} [{t.list_name}]{due_s}")
            return "\n".join(lines), meta

        if cmd.action == "due_today":
            due_today, overdue = self.store.list_due_today_and_overdue(now)
            combined = overdue + due_today
            if not combined:
                return self._with_address("Nothing due today or overdue.", address_book), meta
            lines = [f"Tasks for today ({len(combined)}):"]
            for t in overdue:
                lines.append(f"- #{t.id} {t.title} (OVERDUE {t.due_at.strftime('%b %d %H:%M') if t.due_at else ''})")
            for t in due_today:
                lines.append(f"- #{t.id} {t.title} (Today {t.due_at.strftime('%H:%M') if t.due_at else ''})")
            return "\n".join(lines), meta

        if cmd.action == "overdue_tasks":
            _, overdue = self.store.list_due_today_and_overdue(now)
            if not overdue:
                return self._with_address("You have no overdue tasks.", address_book), meta
            lines = [f"Overdue tasks ({len(overdue)}):"]
            for t in overdue:
                lines.append(f"- #{t.id} {t.title} (due {t.due_at.strftime('%b %d %H:%M') if t.due_at else ''})")
            return "\n".join(lines), meta

        if cmd.action == "complete_task" and cmd.target_id is not None:
            res = self.complete_task(cmd.target_id, done=True)
            if res is None:
                return f"I couldn't find task #{cmd.target_id}.", meta
            meta["tasks_modified"] = True
            meta["task_completed"] = True
            meta["all_today_done"] = res.all_today_done
            meta["reminder_changed"] = True
            extra = ""
            if res.next_task is not None and res.next_task.due_at is not None:
                extra = f" Next scheduled for {res.next_task.due_at.strftime('%b %d %H:%M')}."
            elif res.all_today_done:
                extra = " All tasks for today are done!"
            msg = f"Completed task #{res.completed_task.id}: {res.completed_task.title}.{extra}"
            return self._with_address(msg, address_book), meta

        if cmd.action == "delete_task" and cmd.target_id is not None:
            ok = self.delete_task(cmd.target_id)
            if not ok:
                return f"I couldn't find task #{cmd.target_id}.", meta
            meta["tasks_modified"] = True
            meta["reminder_changed"] = True
            return self._with_address(f"Deleted task #{cmd.target_id}.", address_book), meta

        if cmd.action == "snooze_task" and cmd.target_id is not None:
            mins = cmd.snooze_minutes or 10
            updated = self.snooze_task(cmd.target_id, minutes=mins)
            if updated is None or updated.due_at is None:
                return f"I couldn't snooze task #{cmd.target_id}.", meta
            meta["tasks_modified"] = True
            meta["reminder_changed"] = True
            return (
                self._with_address(
                    f"Snoozed task #{updated.id} to {updated.due_at.strftime('%b %d %H:%M')}.",
                    address_book,
                ),
                meta,
            )

        if cmd.action == "reschedule_task" and cmd.target_id is not None:
            updated = self.reschedule_task(
                cmd.target_id,
                cmd.due_at,
                recurrence=cmd.recurrence or None,
            )
            if updated is None or updated.due_at is None:
                return f"I couldn't reschedule task #{cmd.target_id}.", meta
            meta["tasks_modified"] = True
            meta["reminder_changed"] = True
            return (
                self._with_address(
                    f"Rescheduled task #{updated.id} to {updated.due_at.strftime('%b %d %H:%M')}.",
                    address_book,
                ),
                meta,
            )

        if cmd.action == "add_note":
            note = self.store.add_note(
                cmd.title,
                body=cmd.body,
                tags=list(cmd.tags),
                now=now,
            )
            meta["notes_modified"] = True
            return self._with_address(f"Saved note #{note.id}: {note.title}.", address_book), meta

        if cmd.action == "list_notes":
            notes = self.store.list_notes(limit=15)
            if not notes:
                return self._with_address("You haven't saved any notes yet.", address_book), meta
            lines = ["Saved notes:"]
            for n in notes:
                preview = n.body[:60] + ("..." if len(n.body) > 60 else "")
                lines.append(f"- #{n.id} {n.title}: {preview}" if preview else f"- #{n.id} {n.title}")
            return "\n".join(lines), meta

        if cmd.action == "search_notes":
            notes = self.store.search_notes(cmd.query, limit=10)
            if not notes:
                return f"No notes found matching '{cmd.query}'.", meta
            lines = [f"Notes matching '{cmd.query}':"]
            for n in notes:
                preview = n.body[:80] + ("..." if len(n.body) > 80 else "")
                lines.append(f"- #{n.id} {n.title}: {preview}" if preview else f"- #{n.id} {n.title}")
            return "\n".join(lines), meta

        if cmd.action == "delete_note" and cmd.target_id is not None:
            ok = self.store.delete_note(cmd.target_id)
            if not ok:
                return f"I couldn't find note #{cmd.target_id}.", meta
            meta["notes_modified"] = True
            return self._with_address(f"Deleted note #{cmd.target_id}.", address_book), meta

        return "Done.", meta

    @staticmethod
    def _with_address(msg: str, address_book: AddressBook | None) -> str:
        if address_book is None:
            return msg
        name = address_book.next_name()
        if not name:
            return msg
        if msg.endswith("."):
            return f"{msg[:-1]}, {name.lower()}."
        return f"{msg} {name.lower()}"
