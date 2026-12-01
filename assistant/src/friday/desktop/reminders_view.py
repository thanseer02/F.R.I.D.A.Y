"""Embedded Reminders & Water Tracker view inside ChatPanel."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from friday.core.config import WellnessSection
from friday.core.reminders.models import (
    FixedTimesSchedule,
    IntervalSchedule,
    OneOffSchedule,
    Reminder,
    WaterProgress,
)
from friday.desktop.theme import PanelMetrics, ThemePalette


class _WaterHistoryChart(QWidget):
    """Compact 7-day water bar chart drawn with QPainter."""

    def __init__(self, palette: ThemePalette, parent: Any | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._days: list[WaterProgress] = []
        self.setFixedHeight(52)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def set_history(self, days: list[WaterProgress]) -> None:
        self._days = list(days[-7:])
        self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(2, 2, -2, -2)
        painter.setPen(QColor(self._palette.border))
        painter.setBrush(QColor(self._palette.bg))
        painter.drawRoundedRect(rect, 8, 8)

        if not self._days:
            return

        max_val = max(max(d.glasses, d.goal, 1) for d in self._days)
        count = len(self._days)
        slot_w = max(12.0, (rect.width() - 16.0) / count)
        bar_w = min(20.0, slot_w * 0.55)
        chart_h = max(12.0, rect.height() - 22.0)
        base_y = rect.bottom() - 15.0

        font = QFont(painter.font())
        font.setPointSize(8)
        painter.setFont(font)
        for idx, day in enumerate(self._days):
            cx = rect.left() + 8.0 + idx * slot_w + slot_w / 2.0
            ratio = min(1.0, day.glasses / max_val)
            h = max(2.0, ratio * chart_h) if day.glasses > 0 else 2.0
            bar_color = QColor(self._palette.accent) if day.glasses > 0 else QColor(self._palette.border)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bar_color)
            painter.drawRoundedRect(QRectF(cx - bar_w / 2.0, base_y - h, bar_w, h), 3, 3)

            painter.setPen(QColor(self._palette.text_muted))
            label = day.date[-2:]
            painter.drawText(
                QRectF(cx - slot_w / 2.0, base_y + 2, slot_w, 12),
                Qt.AlignmentFlag.AlignCenter,
                label,
            )


class RemindersView(QWidget):
    """Wellness dashboard embedded inside ChatPanel."""

    back_requested = Signal()
    water_plus_clicked = Signal()
    reminder_toggled = Signal(int, bool)
    reminder_deleted = Signal(int)
    reminder_edited = Signal(int, str)  # id, new schedule text
    custom_reminder_added = Signal(str, str, str, bool)  # title, mode, value, weekdays_only
    settings_saved = Signal(str, str, str, str, int)  # active_s, active_e, quiet_s, quiet_e, goal
    visibility_changed = Signal(bool)

    def __init__(
        self,
        palette: ThemePalette,
        *,
        metrics: PanelMetrics | None = None,
        parent: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette
        self._metrics = metrics or PanelMetrics.from_config()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        # Header
        header = QHBoxLayout()
        header.setSpacing(4)
        title = QLabel("Wellness", self)
        title.setObjectName("PanelTitle")
        back_btn = QPushButton("Back", self)
        back_btn.setMinimumHeight(max(24, self._metrics.icon_btn_size))
        back_btn.clicked.connect(self.back_requested.emit)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(back_btn)
        root.addLayout(header)

        # Water tracker row
        water_row = QHBoxLayout()
        water_row.setSpacing(4)
        self._water_lbl = QLabel("Water: 0 of 8", self)
        self._plus_btn = QPushButton("+1", self)
        self._plus_btn.setToolTip("Log 1 glass of water")
        self._plus_btn.setMinimumHeight(24)
        self._plus_btn.clicked.connect(self.water_plus_clicked.emit)
        water_row.addWidget(self._water_lbl)
        water_row.addStretch(1)
        water_row.addWidget(self._plus_btn)
        root.addLayout(water_row)

        self._chart = _WaterHistoryChart(palette, self)
        self._chart.setFixedHeight(max(44, round(52 * self._metrics.scale)))
        root.addWidget(self._chart)

        # Scrollable settings + reminders list
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        inner = QWidget(scroll)
        self._inner_layout = QVBoxLayout(inner)
        self._inner_layout.setContentsMargins(0, 0, 2, 0)
        self._inner_layout.setSpacing(4)

        # Reminders container
        self._list_layout = QVBoxLayout()
        self._list_layout.setSpacing(4)
        self._inner_layout.addLayout(self._list_layout)

        # Add custom reminder row
        add_lbl = QLabel("Add custom reminder", inner)
        add_lbl.setObjectName("PanelStatus")
        self._inner_layout.addWidget(add_lbl)

        add_row1 = QHBoxLayout()
        self._new_title = QLineEdit(inner)
        self._new_title.setPlaceholderText("Title (e.g. Stretch)")
        self._new_mode = QComboBox(inner)
        self._new_mode.addItems(["Fixed (HH:MM)", "Interval (min)"])
        add_row1.addWidget(self._new_title, stretch=1)
        add_row1.addWidget(self._new_mode)
        self._inner_layout.addLayout(add_row1)

        add_row2 = QHBoxLayout()
        self._new_val = QLineEdit(inner)
        self._new_val.setPlaceholderText("15:30 or 45")
        self._new_weekdays = QCheckBox("Weekdays", inner)
        add_btn = QPushButton("Add", inner)
        add_btn.clicked.connect(self._on_add_custom)
        add_row2.addWidget(self._new_val, stretch=1)
        add_row2.addWidget(self._new_weekdays)
        add_row2.addWidget(add_btn)
        self._inner_layout.addLayout(add_row2)

        # Active / Quiet hours & water goal
        cfg_lbl = QLabel("Schedule & Goal", inner)
        cfg_lbl.setObjectName("PanelStatus")
        self._inner_layout.addWidget(cfg_lbl)

        hours_row = QHBoxLayout()
        self._active_s = QLineEdit("09:00", inner)
        self._active_e = QLineEdit("22:00", inner)
        self._quiet_s = QLineEdit("22:30", inner)
        self._quiet_e = QLineEdit("08:30", inner)
        for box in (self._active_s, self._active_e, self._quiet_s, self._quiet_e):
            box.setMaximumWidth(42)
        hours_row.addWidget(QLabel("Act:", inner))
        hours_row.addWidget(self._active_s)
        hours_row.addWidget(self._active_e)
        hours_row.addWidget(QLabel("Q:", inner))
        hours_row.addWidget(self._quiet_s)
        hours_row.addWidget(self._quiet_e)
        self._inner_layout.addLayout(hours_row)

        goal_row = QHBoxLayout()
        self._goal_spin = QSpinBox(inner)
        self._goal_spin.setRange(1, 24)
        self._goal_spin.setValue(8)
        save_cfg_btn = QPushButton("Save settings", inner)
        save_cfg_btn.clicked.connect(self._on_save_settings)
        goal_row.addWidget(QLabel("Water goal:", inner))
        goal_row.addWidget(self._goal_spin)
        goal_row.addStretch(1)
        goal_row.addWidget(save_cfg_btn)
        self._inner_layout.addLayout(goal_row)

        self._disclaimer = QLabel(
            "General wellness tips, not medical advice. If you have a medical condition, "
            "follow your doctor's guidance.",
            inner,
        )
        self._disclaimer.setWordWrap(True)
        self._disclaimer.setObjectName("PanelStatus")
        self._inner_layout.addWidget(self._disclaimer)
        self._inner_layout.addStretch(1)

        scroll.setWidget(inner)
        root.addWidget(scroll, stretch=1)
        self.apply_theme(palette)

    def set_metrics(self, metrics: PanelMetrics) -> None:
        self._metrics = metrics
        self._chart.setFixedHeight(max(44, round(52 * metrics.scale)))
        self.apply_theme(self._palette)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._chart.apply_theme(palette)
        self._water_lbl.setStyleSheet(
            f"color: {palette.text}; font-size: {self._metrics.chip_font_size}px; font-weight: 600;"
        )

    def update_water(self, today: WaterProgress, history: list[WaterProgress]) -> None:
        """Update today's water count and 7-day chart."""
        self._water_lbl.setText(f"Water today: {today.glasses} of {today.goal} glasses")
        self._chart.set_history(history)

    def set_config(self, cfg: WellnessSection) -> None:
        """Populate editable active/quiet hours and water goal inputs."""
        self._active_s.setText(cfg.active_start)
        self._active_e.setText(cfg.active_end)
        self._quiet_s.setText(cfg.quiet_start)
        self._quiet_e.setText(cfg.quiet_end)
        self._goal_spin.setValue(cfg.water_goal)

    def update_reminders(
        self,
        items: list[tuple[Reminder, datetime | None]],
    ) -> None:
        """Render the list of reminders with toggles, next due time, edit, and delete."""
        while self._list_layout.count():
            child = self._list_layout.takeAt(0)
            w = child.widget() if child is not None else None
            if w is not None:
                w.deleteLater()

        for rem, next_dt in items:
            if rem.id is None:
                continue
            row_widget = QFrame(self)
            row_widget.setStyleSheet(
                f"QFrame {{ background: {self._palette.bg}; border: 1px solid {self._palette.border}; "
                "border-radius: 8px; padding: 3px; }"
            )
            rl = QHBoxLayout(row_widget)
            rl.setContentsMargins(6, 4, 6, 4)
            rl.setSpacing(6)

            toggle = QCheckBox(row_widget)
            toggle.setChecked(rem.enabled)
            rid = rem.id
            toggle.toggled.connect(
                lambda checked, r_id=rid: self.reminder_toggled.emit(r_id, checked)
            )

            next_str = f"Next {next_dt:%H:%M}" if next_dt else "Off / paused"
            sched_txt = _short_schedule(rem)
            info = QLabel(f"<b>{rem.title}</b><br><small>{sched_txt} | {next_str}</small>", row_widget)
            info.setWordWrap(True)
            info.setStyleSheet(f"color: {self._palette.text}; font-size: 11px; border: none;")

            edit_box = QLineEdit(row_widget)
            edit_box.setMaximumWidth(68)
            edit_box.setText(_editable_schedule_token(rem))
            edit_box.setToolTip("Edit time (HH:MM) or interval (minutes) and press Enter")
            edit_box.returnPressed.connect(
                lambda r_id=rid, eb=edit_box: self.reminder_edited.emit(r_id, eb.text().strip())
            )

            del_btn = QPushButton("Del", row_widget)
            del_btn.setFixedWidth(36)
            del_btn.clicked.connect(lambda _c=False, r_id=rid: self.reminder_deleted.emit(r_id))

            rl.addWidget(toggle)
            rl.addWidget(info, stretch=1)
            rl.addWidget(edit_box)
            rl.addWidget(del_btn)
            self._list_layout.addWidget(row_widget)

    def _on_add_custom(self) -> None:
        title = self._new_title.text().strip()
        val = self._new_val.text().strip()
        if not title or not val:
            return
        mode = "interval" if self._new_mode.currentIndex() == 1 else "fixed"
        self.custom_reminder_added.emit(title, mode, val, self._new_weekdays.isChecked())
        self._new_title.clear()
        self._new_val.clear()

    def _on_save_settings(self) -> None:
        self.settings_saved.emit(
            self._active_s.text().strip(),
            self._active_e.text().strip(),
            self._quiet_s.text().strip(),
            self._quiet_e.text().strip(),
            int(self._goal_spin.value()),
        )

    def showEvent(self, event: Any) -> None:
        self.visibility_changed.emit(True)
        super().showEvent(event)

    def hideEvent(self, event: Any) -> None:
        self.visibility_changed.emit(False)
        super().hideEvent(event)


def _short_schedule(rem: Reminder) -> str:
    s = rem.schedule
    if isinstance(s, IntervalSchedule):
        return f"Every {s.every_minutes}m"
    if isinstance(s, FixedTimesSchedule):
        return ", ".join(s.times[:3]) + ("..." if len(s.times) > 3 else "")
    if isinstance(s, OneOffSchedule):
        return f"Once {s.at:%H:%M}"
    return ""


def _editable_schedule_token(rem: Reminder) -> str:
    s = rem.schedule
    if isinstance(s, IntervalSchedule):
        return str(s.every_minutes)
    if isinstance(s, FixedTimesSchedule):
        return ",".join(s.times)
    if isinstance(s, OneOffSchedule):
        return s.at.strftime("%H:%M")
    return ""
