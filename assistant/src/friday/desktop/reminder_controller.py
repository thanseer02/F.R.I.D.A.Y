"""Desktop reminder scheduler controller owning ONE single-shot QTimer."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import re
import time
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from friday.core.address import AddressBook
from friday.core.config import AssistantConfig
from friday.core.focus_guard import FocusGuard, FocusPriority
from friday.core.reminders.models import (
    DueReminder,
    FixedTimesSchedule,
    IntervalSchedule,
    OneOffSchedule,
    Reminder,
)
from friday.core.reminders.scheduler import (
    find_missed_reminders,
    next_due,
    next_occurrence_for_reminder,
)
from friday.core.reminders.state import ReminderStateStore
from friday.core.reminders.store import ReminderStore
from friday.core.reminders.tips import TipLibrary, friendly_message_for_reminder
from friday.desktop.animator import CharacterState
from friday.desktop.bubble import SpeechBubble
from friday.desktop.character import CharacterWidget
from friday.desktop.reminder_card import ReminderCard
from friday.desktop.reminders_view import RemindersView
from friday.desktop.tray import TrayManager


class ReminderController(QObject):
    """Manages SQLite-backed wellness reminders with a single single-shot QTimer."""

    timer_armed = Signal(str)
    task_reminder_done = Signal(int)
    task_reminder_snoozed = Signal(int, int)

    def __init__(
        self,
        *,
        store: ReminderStore,
        config: AssistantConfig,
        tips: TipLibrary,
        character: CharacterWidget,
        bubble: SpeechBubble,
        card: ReminderCard,
        reminders_view: RemindersView,
        tray: TrayManager | None = None,
        clock: Callable[[], datetime] | None = None,
        address_book: AddressBook | None = None,
        on_address_changed: Callable[[], None] | None = None,
        state_store: ReminderStateStore | None = None,
        focus_guard: FocusGuard | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.config = config
        self.tips = tips
        self.character = character
        self.bubble = bubble
        self.card = card
        self.reminders_view = reminders_view
        self.tray = tray
        self._clock = clock or datetime.now
        self._address_book = address_book
        self._on_address_changed = on_address_changed
        self._state_store = state_store
        self._focus_guard = focus_guard

        # ONE single-shot timer pointing at the next due reminder (no polling!)
        self._next_timer = QTimer(self)
        self._next_timer.setSingleShot(True)
        self._next_timer.timeout.connect(self._on_timer_fired)

        self._armed_reminder_id: int | None = None
        self._armed_due_at: datetime | None = None
        self._expected_fire_epoch: float | None = None

        self._wire_signals()

    def _wire_signals(self) -> None:
        self.card.drank_clicked.connect(self.on_drank)
        self.card.done_clicked.connect(self.on_done)
        self.card.snooze_clicked.connect(self.on_snooze)
        self.card.skip_clicked.connect(self.on_skip)
        self.card.catchup_dismissed.connect(self.on_catchup_dismissed)

        self.reminders_view.water_plus_clicked.connect(self.log_water_glass)
        self.reminders_view.reminder_toggled.connect(self.toggle_reminder)
        self.reminders_view.reminder_deleted.connect(self.delete_reminder)
        self.reminders_view.reminder_edited.connect(self.edit_reminder_schedule)
        self.reminders_view.custom_reminder_added.connect(self.add_custom_reminder)
        self.reminders_view.settings_saved.connect(self.update_settings)
        self.reminders_view.visibility_changed.connect(
            lambda vis: self.refresh_view() if vis else None
        )

    def start(self) -> None:
        """Initialize store, check any missed reminders within 2h, and arm next timer."""
        self.store.initialize(self.config.wellness)
        self.check_and_arm()

    def stop(self) -> None:
        """Stop the single-shot timer cleanly."""
        self._next_timer.stop()
        self._armed_reminder_id = None
        self._armed_due_at = None
        self._expected_fire_epoch = None

    def is_timer_active(self) -> bool:
        """Return True if a single-shot reminder timer is currently armed."""
        return self._next_timer.isActive()

    def _get_dnd_until(self) -> datetime | None:
        raw = self.store.get_meta("dnd_until")
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw)
            if dt <= self._clock():
                self.store.set_meta("dnd_until", None)
                return None
            return dt
        except ValueError:
            return None

    def check_and_arm(self) -> None:
        """Evaluate missed reminders (wake/catch-up), refresh UI, and arm next timer."""
        now = self._clock()
        reminders = self.store.list_reminders()
        dnd_until = self._get_dnd_until()

        last_check_raw = self.store.get_meta("last_scheduler_check")
        last_check: datetime | None = None
        if last_check_raw:
            try:
                last_check = datetime.fromisoformat(last_check_raw)
            except ValueError:
                last_check = None

        self.store.set_meta("last_scheduler_check", now.isoformat())

        if last_check is not None and self.config.wellness.enabled:
            missed = find_missed_reminders(
                reminders,
                last_check,
                now,
                self.config.wellness,
                max_age_hours=2.0,
                dnd_until=dnd_until,
            )
            if len(missed) > 1:
                self._present_catchup(missed, now)
                self._arm_next(reminders, now, dnd_until)
                self.refresh_view()
                return
            if len(missed) == 1:
                self._present_due(missed[0].reminder, missed[0].due_at, now)
                reminders = self.store.list_reminders()

        self._arm_next(reminders, now, dnd_until)
        self.refresh_view()

    def _arm_next(
        self,
        reminders: list[Reminder],
        now: datetime,
        dnd_until: datetime | None,
    ) -> None:
        self._next_timer.stop()
        self._armed_reminder_id = None
        self._armed_due_at = None
        self._expected_fire_epoch = None

        if not self.config.wellness.enabled:
            return

        upcoming = next_due(
            reminders,
            now,
            self.config.wellness,
            dnd_until=dnd_until,
        )
        if upcoming is None:
            return

        reminder, due_at = upcoming
        delay_sec = max(0.05, (due_at - now).total_seconds())
        # Cap individual QTimer wait at 24h (QTimer max is ~24.8 days, 24h cleanly catches midnight).
        delay_ms = max(50, min(int(delay_sec * 1000), 86_400_000))
        self._armed_reminder_id = reminder.id
        self._armed_due_at = due_at
        self._expected_fire_epoch = time.time() + (delay_ms / 1000.0)
        self._next_timer.start(delay_ms)
        self.timer_armed.emit(due_at.isoformat())

    def _on_timer_fired(self) -> None:
        """Handle single-shot timer fire, including wake/clock-jump catch-up."""
        now = self._clock()
        if self._expected_fire_epoch is not None and abs(time.time() - self._expected_fire_epoch) > 15.0:
            self.check_and_arm()
            return

        reminders = self.store.list_reminders()
        dnd_until = self._get_dnd_until()
        self.store.set_meta("last_scheduler_check", now.isoformat())

        target = next((r for r in reminders if r.id == self._armed_reminder_id), None)
        if target is not None and target.enabled:
            self._present_due(target, self._armed_due_at or now, now)
            reminders = self.store.list_reminders()

        self._arm_next(reminders, now, dnd_until)
        self.refresh_view()

    def on_system_resume_or_active(self) -> None:
        """Re-evaluate missed reminders when app becomes active (wake/clock change)."""
        if self._armed_due_at is not None and self._clock() >= self._armed_due_at:
            self.check_and_arm()

    def _present_due(self, reminder: Reminder, due_at: datetime, now: datetime) -> None:
        if (
            self._state_store is not None
            and reminder.id is not None
            and isinstance(reminder.schedule, FixedTimesSchedule)
            and self._state_store.fired_today(reminder.id, now.date())
        ):
            return

        if self._focus_guard is not None and self._focus_guard.should_defer(FocusPriority.REMINDER):
            self._focus_guard.defer(FocusPriority.REMINDER, reminder.kind, (reminder, due_at))
            return

        if self._state_store is not None and reminder.id is not None:
            self._state_store.mark_fired(reminder.id, now)

        reminder.last_fired_at = now
        reminder.snooze_until = None
        if isinstance(reminder.schedule, OneOffSchedule):
            reminder.enabled = False
        if reminder.id is not None:
            self.store.update_reminder(reminder)
            self.store.log_event(reminder.id, "fired", timestamp=now)

        msg = friendly_message_for_reminder(
            reminder.kind,
            reminder.title,
            address_book=self._address_book,
        )
        if self._on_address_changed is not None:
            self._on_address_changed()
        tip = "Task due" if reminder.kind == "task" else self.tips.next_tip(reminder.category)
        water = self.store.get_water_today(
            now.date(),
            default_goal=self.config.wellness.water_goal,
        )

        _REMINDER_KIND_STATE = {
            "water": CharacterState.REMINDER_WATER,
            "stretch": CharacterState.REMINDER_STRETCH,
            "eyes": CharacterState.REMINDER_EYES,
            "posture": CharacterState.REMINDER_POSTURE,
            "walk": CharacterState.REMINDER_WALK,
            "wind_down": CharacterState.REMINDER_WIND_DOWN,
        }
        self.character.set_state(_REMINDER_KIND_STATE.get(reminder.kind, CharacterState.WAVE))
        self.bubble.show_message(msg, self.character.frameGeometry(), duration_ms=6000)
        self.card.show_reminder(reminder, msg, tip, water, self.character.frameGeometry())

        if self.config.wellness.os_notifications and self.tray is not None:
            self._notify_tray(reminder.title, f"{msg}\n{tip}")
        if self.config.wellness.sound:
            QApplication.beep()

    def _present_catchup(self, missed: list[DueReminder], now: datetime) -> None:
        for item in missed:
            item.reminder.last_fired_at = now
            item.reminder.snooze_until = None
            if isinstance(item.reminder.schedule, OneOffSchedule):
                item.reminder.enabled = False
            if item.reminder.id is not None:
                self.store.update_reminder(item.reminder)
                self.store.log_event(item.reminder.id, "catchup_fired", timestamp=now)

        tip = self.tips.next_tip(missed[0].reminder.category)
        water = self.store.get_water_today(
            now.date(),
            default_goal=self.config.wellness.water_goal,
        )
        self.character.set_state(CharacterState.WAVE)
        self.bubble.show_message(
            f"You missed {len(missed)} reminders while away.",
            self.character.frameGeometry(),
            duration_ms=6000,
        )
        self.card.show_catchup(missed, tip, water, self.character.frameGeometry())

        if self.config.wellness.os_notifications and self.tray is not None:
            self._notify_tray("Friday Wellness", f"You missed {len(missed)} reminders while away.")

    def _notify_tray(self, title: str, body: str) -> None:
        if self.tray is not None and self.tray._tray is not None:
            self.tray._tray.showMessage(title, body)

    def log_water_glass(self) -> None:
        """Increment today's water count (+1 glass) and refresh UI."""
        now = self._clock()
        self.store.log_water(now.date(), delta=1, goal=self.config.wellness.water_goal)
        self.store.log_event(None, "drank_manual", timestamp=now)
        self.character.set_state(CharacterState.HAPPY)
        self.refresh_view()

    def on_drank(self, reminder_id: int) -> None:
        """Handle 'I drank' button on the reminder card."""
        now = self._clock()
        self.store.log_water(now.date(), delta=1, goal=self.config.wellness.water_goal)
        self.store.log_event(reminder_id, "drank", timestamp=now)
        self._reset_skips(reminder_id)
        self.character.set_state(CharacterState.HAPPY)
        self.check_and_arm()

    def on_done(self, reminder_id: int) -> None:
        """Handle 'Done' button on the reminder card."""
        now = self._clock()
        self.store.log_event(reminder_id, "done", timestamp=now)
        self._reset_skips(reminder_id)
        self.character.set_state(CharacterState.HAPPY)
        self.task_reminder_done.emit(reminder_id)
        self.check_and_arm()

    def on_snooze(self, reminder_id: int) -> None:
        """Snooze reminder for configured snooze_minutes."""
        now = self._clock()
        for rem in self.store.list_reminders():
            if rem.id == reminder_id:
                rem.snooze_until = now + timedelta(minutes=self.config.wellness.snooze_minutes)
                self.store.update_reminder(rem)
                break
        self.store.log_event(reminder_id, "snoozed", timestamp=now)
        self.task_reminder_snoozed.emit(reminder_id, self.config.wellness.snooze_minutes)
        self.check_and_arm()

    def on_skip(self, reminder_id: int) -> None:
        """Skip reminder; after 2 consecutive skips for same kind today, back off 1 hour."""
        now = self._clock()
        today_str = now.date().isoformat()
        reminders = self.store.list_reminders()
        target = next((r for r in reminders if r.id == reminder_id), None)
        if target is not None:
            for rem in reminders:
                if rem.kind == target.kind:
                    if rem.last_skip_date != today_str:
                        rem.consecutive_skips = 0
                    rem.consecutive_skips += 1
                    rem.last_skip_date = today_str
                    if rem.consecutive_skips >= 2:
                        rem.backoff_until = now + timedelta(hours=1)
                    self.store.update_reminder(rem)
        self.store.log_event(reminder_id, "skipped", timestamp=now)
        self.check_and_arm()

    def on_catchup_dismissed(self, log_water: bool) -> None:
        """Handle catch-up card dismissal (optionally logging 1 glass)."""
        if log_water:
            self.log_water_glass()
        else:
            self.check_and_arm()

    def _reset_skips(self, reminder_id: int) -> None:
        reminders = self.store.list_reminders()
        target = next((r for r in reminders if r.id == reminder_id), None)
        if target is None:
            return
        for rem in reminders:
            if rem.kind == target.kind and (rem.consecutive_skips > 0 or rem.backoff_until is not None):
                rem.consecutive_skips = 0
                rem.backoff_until = None
                self.store.update_reminder(rem)

    def pause_for_hours(self, hours: int = 1) -> None:
        """Enable Do Not Disturb for ``hours`` hours."""
        until = self._clock() + timedelta(hours=hours)
        self.store.set_meta("dnd_until", until.isoformat())
        self.check_and_arm()

    def pause_until_tomorrow(self) -> None:
        """Enable Do Not Disturb until tomorrow's active_start."""
        now = self._clock()
        tomorrow = now.date() + timedelta(days=1)
        h, m = int(self.config.wellness.active_start[:2]), int(self.config.wellness.active_start[3:])
        until = now.replace(
            year=tomorrow.year,
            month=tomorrow.month,
            day=tomorrow.day,
            hour=h,
            minute=m,
            second=0,
            microsecond=0,
        )
        self.store.set_meta("dnd_until", until.isoformat())
        self.check_and_arm()

    def resume_reminders(self) -> None:
        """Clear Do Not Disturb and re-arm timer."""
        self.store.set_meta("dnd_until", None)
        self.check_and_arm()

    def toggle_reminder(self, reminder_id: int, enabled: bool) -> None:
        """Toggle reminder enabled state and re-arm."""
        self.store.toggle_reminder(reminder_id, enabled)
        self.check_and_arm()

    def delete_reminder(self, reminder_id: int) -> None:
        """Delete reminder and re-arm."""
        self.store.delete_reminder(reminder_id)
        self.check_and_arm()

    def edit_reminder_schedule(self, reminder_id: int, new_value: str) -> None:
        """Update reminder times (HH:MM[,HH:MM]) or interval minutes."""
        reminders = self.store.list_reminders()
        target = next((r for r in reminders if r.id == reminder_id), None)
        if target is None or not new_value:
            return

        if new_value.isdigit() and int(new_value) >= 1:
            mins = int(new_value)
            weekdays = (
                target.schedule.weekdays
                if isinstance(target.schedule, (IntervalSchedule, FixedTimesSchedule))
                else ()
            )
            target.schedule = IntervalSchedule(
                every_minutes=mins,
                start_time=self.config.wellness.active_start,
                end_time=self.config.wellness.active_end,
                weekdays=weekdays,
            )
            self.store.update_reminder(target)
            self.check_and_arm()
            return

        parts = [p.strip() for p in new_value.split(",") if p.strip()]
        if parts and all(re.match(r"^\d{2}:\d{2}$", p) for p in parts):
            weekdays = (
                target.schedule.weekdays
                if isinstance(target.schedule, (IntervalSchedule, FixedTimesSchedule))
                else ()
            )
            target.schedule = FixedTimesSchedule(times=tuple(parts), weekdays=weekdays)
            self.store.update_reminder(target)
            self.check_and_arm()

    def add_custom_reminder(
        self,
        title: str,
        mode: str,
        value: str,
        weekdays_only: bool,
    ) -> None:
        """Create a custom reminder from the RemindersView form."""
        weekdays = (0, 1, 2, 3, 4) if weekdays_only else ()
        if mode == "interval" and value.isdigit() and int(value) >= 1:
            sched: Any = IntervalSchedule(
                every_minutes=int(value),
                start_time=self.config.wellness.active_start,
                end_time=self.config.wellness.active_end,
                weekdays=weekdays,
            )
        elif re.match(r"^\d{1,2}:\d{2}$", value):
            hh, mm = value.split(":")
            sched = FixedTimesSchedule(
                times=(f"{int(hh):02d}:{int(mm):02d}",),
                weekdays=weekdays,
            )
        else:
            return

        self.store.add_reminder(
            Reminder(
                id=None,
                kind="custom",
                title=title,
                schedule=sched,
                enabled=True,
                category="water",
            )
        )
        self.check_and_arm()

    def update_settings(
        self,
        active_start: str,
        active_end: str,
        quiet_start: str,
        quiet_end: str,
        water_goal: int,
    ) -> None:
        """Apply updated active/quiet hours and water goal in memory & store."""
        hhmm = re.compile(r"^\d{2}:\d{2}$")
        if all(hhmm.match(v) for v in (active_start, active_end, quiet_start, quiet_end)):
            self.config.wellness.active_start = active_start
            self.config.wellness.active_end = active_end
            self.config.wellness.quiet_start = quiet_start
            self.config.wellness.quiet_end = quiet_end
        self.config.wellness.water_goal = max(1, int(water_goal))
        self.store.set_water_goal(self.config.wellness.water_goal, self._clock().date())
        self.check_and_arm()

    def refresh_view(self) -> None:
        """Refresh RemindersView water log, 7-day chart, config, and next-due times."""
        now = self._clock()
        dnd_until = self._get_dnd_until()
        reminders = self.store.list_reminders()
        paired = [
            (
                rem,
                next_occurrence_for_reminder(
                    rem,
                    now,
                    self.config.wellness,
                    dnd_until=dnd_until,
                ),
            )
            for rem in reminders
        ]
        today = self.store.get_water_today(
            now.date(),
            default_goal=self.config.wellness.water_goal,
        )
        history = self.store.get_water_history(
            now.date(),
            days=7,
            default_goal=self.config.wellness.water_goal,
        )
        self.reminders_view.set_config(self.config.wellness)
        self.reminders_view.update_water(today, history)
        self.reminders_view.update_reminders(paired)
