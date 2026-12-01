"""Floating speech bubble shown above the character widget."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget

from friday.desktop.theme import ThemePalette
from friday.platform.desktop import get_panel_window_flags


class SpeechBubble(QWidget):
    """Lightweight floating bubble displaying short status or latest reply snippet."""

    def __init__(self, palette: ThemePalette, always_on_top: bool = True) -> None:
        super().__init__(None, get_panel_window_flags(always_on_top))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._palette = palette
        self._duration_ms = 6000
        self._hovered = False
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        self._frame = QFrame(self)
        frame_layout = QVBoxLayout(self._frame)
        frame_layout.setContentsMargins(12, 8, 12, 8)

        self._label = QLabel(self._frame)
        self._label.setWordWrap(True)
        self._label.setMaximumWidth(240)
        frame_layout.addWidget(self._label)
        layout.addWidget(self._frame)

        self.apply_theme(palette)

    def apply_theme(self, palette: ThemePalette) -> None:
        """Update bubble styling for light/dark theme."""
        self._palette = palette
        self._frame.setStyleSheet(
            f"QFrame {{ background-color: {palette.surface}; "
            f"border: 1px solid {palette.border}; border-radius: 12px; }}"
        )
        self._label.setStyleSheet(f"color: {palette.text}; font-size: 12px;")

    def show_message(
        self,
        text: str,
        anchor_rect: QRect,
        *,
        duration_ms: int = 5000,
        is_error: bool = False,
    ) -> None:
        """Display ``text`` cleanly above ``anchor_rect`` within screen bounds."""
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return
        if len(cleaned) > 120:
            cleaned = cleaned[:117] + "..."

        color = self._palette.error_orange if is_error else self._palette.text
        self._label.setStyleSheet(f"color: {color}; font-size: 12px;")
        self._label.setText(cleaned)
        self.adjustSize()

        screen = QApplication.screenAt(anchor_rect.center()) or QApplication.primaryScreen()
        bounds = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

        x = anchor_rect.center().x() - self.width() // 2
        y = anchor_rect.top() - self.height() - 6
        if y < bounds.top():
            y = anchor_rect.bottom() + 6
        x = max(bounds.left() + 8, min(x, bounds.right() - self.width() - 8))
        y = max(bounds.top() + 8, min(y, bounds.bottom() - self.height() - 8))

        self.move(QPoint(x, y))
        self.show()

        self._duration_ms = max(0, int(duration_ms))
        self._hide_timer.stop()
        if self._duration_ms > 0 and not self._hovered:
            self._hide_timer.start(self._duration_ms)

    def enterEvent(self, event: Any) -> None:
        self._hovered = True
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._hovered = False
        if self.isVisible() and self._duration_ms > 0:
            self._hide_timer.start(self._duration_ms)
        super().leaveEvent(event)

    def set_always_on_top(self, always_on_top: bool) -> None:
        """Update always-on-top window flag."""
        was_visible = self.isVisible()
        self.setWindowFlags(get_panel_window_flags(always_on_top))
        if was_visible:
            self.show()

    def hideEvent(self, event: Any) -> None:
        self._hide_timer.stop()
        super().hideEvent(event)
