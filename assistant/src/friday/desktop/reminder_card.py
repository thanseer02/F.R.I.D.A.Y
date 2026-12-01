"""Floating wellness reminder card shown beside the Friday character."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from friday.core.reminders.models import DueReminder, Reminder, WaterProgress
from friday.desktop.theme import ThemePalette
from friday.platform.desktop import get_panel_window_flags


class ReminderCard(QWidget):
    """Popup reminder card with friendly message, tip, water progress, and actions."""

    drank_clicked = Signal(int)
    done_clicked = Signal(int)
    snooze_clicked = Signal(int)
    skip_clicked = Signal(int)
    catchup_dismissed = Signal(bool)  # True if water was logged

    def __init__(
        self,
        palette: ThemePalette,
        *,
        snooze_minutes: int = 10,
        always_on_top: bool = True,
    ) -> None:
        super().__init__(None, get_panel_window_flags(always_on_top))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(264)

        self._palette = palette
        self._snooze_minutes = snooze_minutes
        self._current_reminder_id: int | None = None
        self._catchup_mode = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        self._frame = QFrame(self)
        outer.addWidget(self._frame)
        layout = QVBoxLayout(self._frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        self._title_lbl = QLabel(self._frame)
        self._title_lbl.setWordWrap(True)
        layout.addWidget(self._title_lbl)

        self._tip_lbl = QLabel(self._frame)
        self._tip_lbl.setWordWrap(True)
        layout.addWidget(self._tip_lbl)

        self._progress_lbl = QLabel(self._frame)
        layout.addWidget(self._progress_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self._primary_btn = QPushButton("Done", self._frame)
        self._primary_btn.clicked.connect(self._on_primary)

        self._snooze_btn = QPushButton(f"Snooze {snooze_minutes} min", self._frame)
        self._snooze_btn.clicked.connect(self._on_snooze)

        self._skip_btn = QPushButton("Skip", self._frame)
        self._skip_btn.clicked.connect(self._on_skip)

        btn_row.addWidget(self._primary_btn)
        btn_row.addWidget(self._snooze_btn)
        btn_row.addWidget(self._skip_btn)
        layout.addLayout(btn_row)

        self.apply_theme(palette)

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply light/dark palette styling."""
        self._palette = palette
        self._frame.setStyleSheet(
            f"QFrame {{ background-color: {palette.surface}; "
            f"border: 1px solid {palette.border}; border-radius: 14px; }}"
        )
        self._title_lbl.setStyleSheet(
            f"color: {palette.text}; font-size: 12px; font-weight: 700;"
        )
        self._tip_lbl.setStyleSheet(f"color: {palette.text_muted}; font-size: 11px;")
        self._progress_lbl.setStyleSheet(
            f"color: {palette.accent}; font-size: 10px; font-weight: 600;"
        )
        self._primary_btn.setStyleSheet(
            f"background-color: {palette.user_bubble}; color: {palette.user_text}; "
            "border: none; border-radius: 7px; padding: 4px 8px; font-size: 11px; font-weight: 600;"
        )
        secondary_ss = (
            f"background-color: {palette.surface_alt}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 7px; padding: 4px 7px; font-size: 11px;"
        )
        self._snooze_btn.setStyleSheet(secondary_ss)
        self._skip_btn.setStyleSheet(secondary_ss)

    def set_always_on_top(self, always_on_top: bool) -> None:
        """Update always-on-top window flag."""
        was_visible = self.isVisible()
        self.setWindowFlags(get_panel_window_flags(always_on_top))
        if was_visible:
            self.show()

    def _anchor(self, char_rect: QRect) -> None:
        self.adjustSize()
        screen = QApplication.screenAt(char_rect.center()) or QApplication.primaryScreen()
        bounds = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

        x = char_rect.left() - self.width() - 10
        if x < bounds.left() + 8:
            x = char_rect.right() + 10
        y = char_rect.bottom() - self.height()
        x = max(bounds.left() + 8, min(x, bounds.right() - self.width() - 8))
        y = max(bounds.top() + 8, min(y, bounds.bottom() - self.height() - 8))
        self.move(QPoint(x, y))

    def show_reminder(
        self,
        reminder: Reminder,
        message: str,
        tip: str,
        water: WaterProgress,
        char_rect: QRect,
    ) -> None:
        """Display a single due reminder with tip and action buttons."""
        self._catchup_mode = False
        self._current_reminder_id = reminder.id
        self._title_lbl.setText(message)
        self._tip_lbl.setText(tip)
        self._tip_lbl.setVisible(bool(tip.strip()))
        is_task = reminder.kind == "task"
        self._progress_lbl.setVisible(not is_task)
        self._progress_lbl.setText(f"Water today: {water.glasses} of {water.goal} glasses")

        is_water = reminder.kind == "water" or reminder.kind == "summary"
        self._primary_btn.setText("I drank" if reminder.kind == "water" else "Done")
        self._snooze_btn.setVisible(reminder.kind != "summary")
        self._skip_btn.setVisible(True)
        self._skip_btn.setText("Skip")
        if is_water and reminder.kind == "summary":
            self._title_lbl.setText(
                f"Daily water summary: {water.glasses} of {water.goal} glasses today."
            )

        self._anchor(char_rect)
        self.show()
        self.raise_()

    def show_catchup(
        self,
        missed: list[DueReminder],
        tip: str,
        water: WaterProgress,
        char_rect: QRect,
    ) -> None:
        """Display ONE combined catch-up card when multiple reminders were missed."""
        self._catchup_mode = True
        self._current_reminder_id = None
        titles = ", ".join(dict.fromkeys(m.reminder.title for m in missed[:4]))
        self._title_lbl.setText(f"You missed {len(missed)} reminders while away: {titles}")
        self._tip_lbl.setText(tip)
        self._progress_lbl.setText(f"Water today: {water.glasses} of {water.goal} glasses")

        has_water = any(m.reminder.kind == "water" for m in missed)
        self._primary_btn.setText("I drank" if has_water else "Done")
        self._snooze_btn.setVisible(False)
        self._skip_btn.setVisible(True)
        self._skip_btn.setText("Dismiss")

        self._anchor(char_rect)
        self.show()
        self.raise_()

    def _on_primary(self) -> None:
        self.hide()
        if self._catchup_mode:
            log_water = self._primary_btn.text() == "I drank"
            self.catchup_dismissed.emit(log_water)
            return
        if self._current_reminder_id is not None:
            if self._primary_btn.text() == "I drank":
                self.drank_clicked.emit(self._current_reminder_id)
            else:
                self.done_clicked.emit(self._current_reminder_id)

    def _on_snooze(self) -> None:
        self.hide()
        if not self._catchup_mode and self._current_reminder_id is not None:
            self.snooze_clicked.emit(self._current_reminder_id)

    def _on_skip(self) -> None:
        self.hide()
        if self._catchup_mode:
            self.catchup_dismissed.emit(False)
            return
        if self._current_reminder_id is not None:
            self.skip_clicked.emit(self._current_reminder_id)
