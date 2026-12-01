"""Floating speech bubble shown above the character widget (also serves mini-mode replies)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from friday.desktop.theme import ThemePalette
from friday.platform.desktop import get_panel_window_flags


class SpeechBubble(QWidget):
    """Lightweight floating bubble displaying short status or mini-mode reply snippet."""

    expand_requested = Signal()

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
        layout.setContentsMargins(4, 4, 4, 4)

        self._frame = QFrame(self)
        frame_layout = QVBoxLayout(self._frame)
        frame_layout.setContentsMargins(10, 7, 10, 7)
        frame_layout.setSpacing(4)

        self._label = QLabel(self._frame)
        self._label.setWordWrap(True)
        self._label.setMaximumWidth(236)
        frame_layout.addWidget(self._label)

        self._more_btn = QPushButton("Show more", self._frame)
        self._more_btn.setToolTip("Expand full chat panel")
        self._more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._more_btn.clicked.connect(self._on_more_clicked)
        self._more_btn.hide()
        frame_layout.addWidget(self._more_btn, alignment=Qt.AlignmentFlag.AlignRight)

        layout.addWidget(self._frame)

        self.apply_theme(palette)

    def _on_more_clicked(self) -> None:
        self.hide()
        self.expand_requested.emit()

    def apply_theme(self, palette: ThemePalette) -> None:
        """Update bubble styling for light/dark theme."""
        self._palette = palette
        self._frame.setStyleSheet(
            f"QFrame {{ background-color: {palette.surface}; "
            f"border: 1px solid {palette.border}; border-radius: 10px; }}"
        )
        self._label.setStyleSheet(f"color: {palette.text}; font-size: 11px;")
        self._more_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {palette.accent}; border: none; "
            "font-size: 11px; font-weight: 600; padding: 2px 4px; }}"
            "QPushButton:hover { text-decoration: underline; }"
        )

    @staticmethod
    def _truncate_three_lines(text: str, max_chars: int = 125) -> tuple[str, bool]:
        lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
        if not lines:
            return "", False
        joined = "\n".join(lines[:3])
        clipped = len(lines) > 3
        if len(joined) > max_chars:
            joined = joined[: max_chars - 3].rstrip() + "..."
            clipped = True
        elif clipped:
            joined = joined.rstrip() + "..."
        return joined, clipped

    def show_message(
        self,
        text: str,
        anchor_rect: QRect,
        *,
        duration_ms: int = 5000,
        is_error: bool = False,
        allow_expand: bool = False,
    ) -> None:
        """Display ``text`` cleanly above ``anchor_rect`` within screen bounds."""
        if allow_expand:
            cleaned, clipped = self._truncate_three_lines(text)
        else:
            cleaned = " ".join(text.strip().split())
            clipped = False
            if len(cleaned) > 120:
                cleaned = cleaned[:117] + "..."
        if not cleaned:
            return

        color = self._palette.error_orange if is_error else self._palette.text
        self._label.setStyleSheet(f"color: {color}; font-size: 11px;")
        self._label.setText(cleaned)
        self._more_btn.setVisible(allow_expand and clipped)
        self.adjustSize()

        screen = QApplication.screenAt(anchor_rect.center()) or QApplication.primaryScreen()
        bounds = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

        x = anchor_rect.center().x() - self.width() // 2
        y = anchor_rect.top() - self.height() - 6
        if y < bounds.top() + 8:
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
