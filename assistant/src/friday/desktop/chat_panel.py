"""Compact resizable chat panel (300x380 default) with mini mode, collapsed sources, and code copy."""

from __future__ import annotations

import html
import re
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QIcon,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizeGrip,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from friday.desktop.briefing_card import BriefingCard
from friday.desktop.memory_view import MemoryView
from friday.desktop.permission_card import PermissionCard
from friday.desktop.reminders_view import RemindersView
from friday.desktop.settings_view import SettingsView
from friday.desktop.stats_view import StatsView
from friday.desktop.tasks_view import TasksView
from friday.desktop.theme import (
    PANEL_DEFAULT_HEIGHT,
    PANEL_DEFAULT_WIDTH,
    PANEL_MAX_HEIGHT,
    PANEL_MAX_WIDTH,
    PANEL_MIN_HEIGHT,
    PANEL_MIN_WIDTH,
    PanelMetrics,
    ThemePalette,
    build_panel_stylesheet,
    clamp_panel_size,
)
from friday.platform.desktop import get_panel_window_flags

_FENCED_CODE_RE = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)


def compute_panel_position(
    char_rect: tuple[int, int, int, int],
    panel_size: tuple[int, int],
    screen_bounds: tuple[int, int, int, int],
    *,
    mini_mode: bool = False,
    gap: int = 8,
    margin: int = 8,
) -> tuple[int, int]:
    """Compute top-left (x, y) keeping panel fully inside ``screen_bounds``.

    Args:
        char_rect: ``(x, y, width, height)`` of character frame.
        panel_size: ``(width, height)`` of panel window.
        screen_bounds: ``(left, top, width, height)`` of screen availableGeometry.
        mini_mode: Anchor under character (or flip above) when collapsed.
    """
    cx, cy, cw, ch = char_rect
    pw, ph = panel_size
    bx, by, bw, bh = screen_bounds
    right = bx + bw
    bottom = by + bh

    if mini_mode:
        x = cx + cw // 2 - pw // 2
        y = cy + ch + gap
        if y + ph > bottom - margin:
            y = cy - ph - gap
        x = max(bx + margin, min(x, right - pw - margin))
        y = max(by + margin, min(y, bottom - ph - margin))
        return x, y

    # Prefer left of character; flip to right if clipped on left
    x = cx - pw - gap
    if x < bx + margin:
        x_right = cx + cw + gap
        if x_right + pw <= right - margin:
            x = x_right
        else:
            # Flip above if neither side fits well
            x = cx + cw // 2 - pw // 2
            y = cy - ph - gap
            if y < by + margin:
                y = cy + ch + gap
            x = max(bx + margin, min(x, right - pw - margin))
            y = max(by + margin, min(y, bottom - ph - margin))
            return x, y

    # Align panel bottom with character bottom; flip above character if bottom doesn't fit
    y = cy + ch - ph
    if y < by + margin:
        y = cy
    if y + ph > bottom - margin:
        y = max(by + margin, cy - ph - gap)

    x = max(bx + margin, min(x, right - pw - margin))
    y = max(by + margin, min(y, bottom - ph - margin))
    return x, y


def _paint_icon(size: int, draw_fn: Any) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw_fn(p, size)
    p.end()
    return QIcon(pix)


def _create_stats_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color_hex))
        p.drawRect(2, 9, 3, 5)
        p.drawRect(6, 5, 3, 9)
        p.drawRect(10, 2, 3, 12)

    return _paint_icon(16, _draw)


def _create_reminders_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        c = QColor(color_hex)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(3, 3, 10, 10)
        p.drawLine(8, 5, 8, 8)
        p.drawLine(8, 8, 11, 9)

    return _paint_icon(16, _draw)


def _create_mini_icon(color_hex: str, mini_active: bool) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        p.setPen(QPen(QColor(color_hex), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if mini_active:
            p.drawRect(3, 3, 10, 10)
        else:
            p.drawLine(3, 12, 13, 12)
            p.drawLine(5, 8, 11, 8)

    return _paint_icon(16, _draw)


def _create_settings_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        c = QColor(color_hex)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(5, 5, 6, 6)
        for rx, ry, x2, y2 in ((8, 2, 8, 4), (8, 12, 8, 14), (2, 8, 4, 8), (12, 8, 14, 8)):
            p.drawLine(rx, ry, x2, y2)

    return _paint_icon(16, _draw)


def _create_memory_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        c = QColor(color_hex)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        path = QPainterPath()
        path.moveTo(4.0, 2.5)
        path.lineTo(12.0, 2.5)
        path.lineTo(12.0, 13.5)
        path.lineTo(8.0, 10.5)
        path.lineTo(4.0, 13.5)
        path.closeSubpath()
        p.drawPath(path)

    return _paint_icon(16, _draw)


def _create_tasks_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        c = QColor(color_hex)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(3, 4, 5, 6)
        p.drawLine(5, 6, 7, 3)
        p.drawLine(9, 4, 13, 4)
        p.drawLine(3, 9, 5, 11)
        p.drawLine(5, 11, 7, 8)
        p.drawLine(9, 9, 13, 9)
        p.drawLine(3, 13, 13, 13)

    return _paint_icon(16, _draw)


def _create_briefing_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        c = QColor(color_hex)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(c, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(4, 5, 8, 8, 0, 180 * 16)
        p.drawLine(2, 11, 14, 11)
        p.drawLine(8, 2, 8, 4)
        p.drawLine(3, 4, 4, 5)
        p.drawLine(13, 4, 12, 5)

    return _paint_icon(16, _draw)


def _create_close_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        p.setPen(QPen(QColor(color_hex), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(4, 4, 12, 12)
        p.drawLine(12, 4, 4, 12)

    return _paint_icon(16, _draw)


def _create_send_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color_hex))
        path = QPainterPath()
        path.moveTo(8.0, 2.5)
        path.lineTo(13.5, 13.0)
        path.lineTo(8.0, 10.5)
        path.lineTo(2.5, 13.0)
        path.closeSubpath()
        p.drawPath(path)

    return _paint_icon(16, _draw)


def _create_stop_icon(color_hex: str) -> QIcon:
    def _draw(p: QPainter, _s: int) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color_hex))
        p.drawRoundedRect(4, 4, 8, 8, 1.5, 1.5)

    return _paint_icon(16, _draw)


class _HeaderBar(QFrame):
    """32px header frame supporting double-click mini-mode toggle and context menu."""

    double_clicked = Signal()
    menu_requested = Signal(QPoint)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self.menu_requested.emit(event.globalPos())
        event.accept()


class _ChatInputEdit(QPlainTextEdit):
    """Single-line input box that grows cleanly up to 3 lines; Enter sends."""

    submitted = Signal()
    typing = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                self.typing.emit()
                return
            self.submitted.emit()
            event.accept()
            return
        super().keyPressEvent(event)
        self.typing.emit()


class ChatPanel(QWidget):
    """Compact floating chat panel (default 300x380) with mini mode and resize grip."""

    message_submitted = Signal(str)
    stop_requested = Signal()
    new_chat_requested = Signal()
    typing_activity = Signal()
    closed = Signal()
    size_changed = Signal(int, int)
    mini_mode_changed = Signal(bool)
    briefing_chip_clicked = Signal()

    def __init__(
        self,
        palette: ThemePalette,
        *,
        persona_name: str = "Friday",
        always_on_top: bool = True,
        history_samples: int = 60,
        high_memory_percent: int = 90,
        panel_width: int = PANEL_DEFAULT_WIDTH,
        panel_height: int = PANEL_DEFAULT_HEIGHT,
        font_size: int = 12,
        scale: float = 1.0,
        mini_mode: bool = False,
        opacity: float = 1.0,
    ) -> None:
        super().__init__(None, get_panel_window_flags(always_on_top))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._palette = palette
        self._persona_name = persona_name
        self._metrics = PanelMetrics.from_config(font_size=font_size, scale=scale)
        self._full_size: tuple[int, int] = clamp_panel_size(panel_width, panel_height)
        self._mini_mode = bool(mini_mode)
        self._unfocused_opacity = max(0.85, min(1.0, float(opacity)))
        self._resizing_by_user = False

        self._messages: list[dict[str, Any]] = []
        self._code_blocks: list[str] = []
        self._streaming_text = ""
        self._streaming_sources: list[dict[str, str]] = []
        self._is_streaming = False
        self._last_anchor_rect: QRect | None = None
        self._all_suggestions: list[str] = []
        self._chips_expanded = False
        self._task_chip_label: str | None = None
        self._briefing_chip_label: str | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._root = QFrame(self)
        self._root.setObjectName("PanelRoot")
        outer.addWidget(self._root)

        m = self._metrics
        root_outer_layout = QVBoxLayout(self._root)
        root_outer_layout.setContentsMargins(m.outer_margin, m.outer_margin, m.outer_margin, m.outer_margin)
        root_outer_layout.setSpacing(0)

        self._stack = QStackedWidget(self._root)
        root_outer_layout.addWidget(self._stack, stretch=1)

        # Bottom-right resize grip overlay row
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 0, 0)
        grip_row.addStretch(1)
        self._size_grip = QSizeGrip(self._root)
        self._size_grip.setFixedSize(12, 12)
        self._size_grip.setToolTip("Drag to resize")
        grip_row.addWidget(self._size_grip)
        root_outer_layout.addLayout(grip_row)

        self._chat_page = QWidget(self._root)
        root_layout = QVBoxLayout(self._chat_page)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(m.layout_spacing)

        # Compact 32px Header (icon buttons only, double-click toggles Mini mode)
        self._header_bar = _HeaderBar(self._chat_page)
        self._header_bar.setObjectName("PanelHeader")
        self._header_bar.setFixedHeight(m.header_height)
        self._header_bar.double_clicked.connect(self.toggle_mini_mode)
        self._header_bar.menu_requested.connect(self._show_panel_menu)

        header = QHBoxLayout(self._header_bar)
        header.setContentsMargins(2, 0, 0, 0)
        header.setSpacing(2)

        self._title_label = QLabel(persona_name, self._header_bar)
        self._title_label.setObjectName("PanelTitle")
        self._status_label = QLabel("", self._header_bar)
        self._status_label.setObjectName("PanelStatus")
        self._status_label.hide()

        header.addWidget(self._title_label)
        header.addStretch(1)

        btn_sz = QSize(m.icon_btn_size, m.icon_btn_size)
        icon_sz = QSize(15, 15)

        self._stats_btn = QPushButton("", self._header_bar)
        self._stats_btn.setObjectName("HeaderIconBtn")
        self._stats_btn.setFixedSize(btn_sz)
        self._stats_btn.setIconSize(icon_sz)
        self._stats_btn.setToolTip("Show resource stats")
        self._stats_btn.clicked.connect(self.show_stats)

        self._reminders_btn = QPushButton("", self._header_bar)
        self._reminders_btn.setObjectName("HeaderIconBtn")
        self._reminders_btn.setFixedSize(btn_sz)
        self._reminders_btn.setIconSize(icon_sz)
        self._reminders_btn.setToolTip("Wellness & reminders")
        self._reminders_btn.clicked.connect(self.show_reminders)

        self._mini_btn = QPushButton("", self._header_bar)
        self._mini_btn.setObjectName("HeaderIconBtn")
        self._mini_btn.setFixedSize(btn_sz)
        self._mini_btn.setIconSize(icon_sz)
        self._mini_btn.setToolTip("Mini mode (or double-click header)")
        self._mini_btn.clicked.connect(self.toggle_mini_mode)

        self._settings_btn = QPushButton("", self._header_bar)
        self._settings_btn.setObjectName("HeaderIconBtn")
        self._settings_btn.setFixedSize(btn_sz)
        self._settings_btn.setIconSize(icon_sz)
        self._settings_btn.setToolTip("Settings")
        self._settings_btn.clicked.connect(self.show_settings)

        self._memory_btn = QPushButton("", self._header_bar)
        self._memory_btn.setObjectName("HeaderIconBtn")
        self._memory_btn.setFixedSize(btn_sz)
        self._memory_btn.setIconSize(icon_sz)
        self._memory_btn.setToolTip("Long-term memory")
        self._memory_btn.clicked.connect(self.show_memory)

        self._tasks_btn = QPushButton("", self._header_bar)
        self._tasks_btn.setObjectName("HeaderIconBtn")
        self._tasks_btn.setFixedSize(btn_sz)
        self._tasks_btn.setIconSize(icon_sz)
        self._tasks_btn.setToolTip("Tasks & notes")
        self._tasks_btn.clicked.connect(self.show_tasks)

        self._tasks_badge = QLabel("", self._tasks_btn)
        self._tasks_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tasks_badge.setFixedSize(13, 13)
        self._tasks_badge.move(max(0, m.icon_btn_size - 13), 0)
        self._tasks_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._tasks_badge.hide()

        self._briefing_btn = QPushButton("", self._header_bar)
        self._briefing_btn.setObjectName("HeaderIconBtn")
        self._briefing_btn.setFixedSize(btn_sz)
        self._briefing_btn.setIconSize(icon_sz)
        self._briefing_btn.setToolTip("Daily briefing")
        self._briefing_btn.clicked.connect(self._on_briefing_chip_or_btn)

        self._close_btn = QPushButton("", self._header_bar)
        self._close_btn.setObjectName("HeaderIconBtn")
        self._close_btn.setFixedSize(btn_sz)
        self._close_btn.setIconSize(icon_sz)
        self._close_btn.setToolTip("Close (Esc)")
        self._close_btn.clicked.connect(self.hide)

        header.addWidget(self._stats_btn)
        header.addWidget(self._reminders_btn)
        header.addWidget(self._briefing_btn)
        header.addWidget(self._tasks_btn)
        header.addWidget(self._memory_btn)
        header.addWidget(self._settings_btn)
        header.addWidget(self._mini_btn)
        header.addWidget(self._close_btn)
        root_layout.addWidget(self._header_bar)

        # Search indicator pill
        self._search_pill = QLabel("", self._chat_page)
        self._search_pill.setObjectName("SearchPill")
        self._search_pill.setWordWrap(True)
        self._search_pill.hide()
        root_layout.addWidget(self._search_pill)

        # Chat transcript view
        self._chat_view = QTextBrowser(self._chat_page)
        self._chat_view.setObjectName("ChatView")
        self._chat_view.setOpenLinks(False)
        self._chat_view.anchorClicked.connect(self._on_anchor_clicked)
        root_layout.addWidget(self._chat_view, stretch=1)

        # Suggestion chips (max 2 compact rows + "..." overflow chip)
        self._chips_wrap = QWidget(self._chat_page)
        self._chips_vlayout = QVBoxLayout(self._chips_wrap)
        self._chips_vlayout.setContentsMargins(0, 0, 0, 0)
        self._chips_vlayout.setSpacing(4)
        self._chips_wrap.hide()
        root_layout.addWidget(self._chips_wrap)

        self.permission_card = PermissionCard(palette, metrics=m, parent=self._chat_page)
        root_layout.addWidget(self.permission_card)

        # Input row (32px default up to 3 lines + 28px round Send/Stop button)
        input_row = QHBoxLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(6)

        self._input = _ChatInputEdit(self._chat_page)
        self._input.setObjectName("PromptInput")
        self._input.setPlaceholderText("Message Friday...")
        self._input.setFixedHeight(m.input_min_height)
        self._input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._input.textChanged.connect(self._sync_input_height)
        self._input.submitted.connect(self._on_submit)
        self._input.typing.connect(self.typing_activity.emit)
        input_row.addWidget(self._input, stretch=1)

        self._send_btn = QPushButton("", self._chat_page)
        self._send_btn.setObjectName("SendButton")
        self._send_btn.setFixedSize(m.send_btn_size, m.send_btn_size)
        self._send_btn.setIconSize(QSize(14, 14))
        self._send_btn.setToolTip("Send message")
        self._send_btn.clicked.connect(self._on_submit)
        input_row.addWidget(self._send_btn)

        self._stop_btn = QPushButton("", self._chat_page)
        self._stop_btn.setObjectName("StopButton")
        self._stop_btn.setFixedSize(m.send_btn_size, m.send_btn_size)
        self._stop_btn.setIconSize(QSize(14, 14))
        self._stop_btn.setToolTip("Stop generation")
        self._stop_btn.clicked.connect(self.stop_requested.emit)
        self._stop_btn.hide()
        input_row.addWidget(self._stop_btn)

        root_layout.addLayout(input_row)

        self.stats_view = StatsView(
            palette,
            history_samples=history_samples,
            high_memory_percent=high_memory_percent,
            metrics=m,
            parent=self._root,
        )
        self.stats_view.back_requested.connect(self.show_chat)

        self.reminders_view = RemindersView(palette, metrics=m, parent=self._root)
        self.reminders_view.back_requested.connect(self.show_chat)

        self.settings_view = SettingsView(palette, metrics=m, parent=self._root)
        self.settings_view.back_requested.connect(self.show_chat)

        self.memory_view = MemoryView(palette, metrics=m, parent=self._root)
        self.memory_view.back_requested.connect(self.show_chat)

        self.tasks_view = TasksView(palette, metrics=m, parent=self._root)
        self.tasks_view.back_requested.connect(self.show_chat)

        self.briefing_card = BriefingCard(palette, metrics=m, parent=self._root)
        self.briefing_card.back_requested.connect(self.show_chat)

        self._stack.addWidget(self._chat_page)
        self._stack.addWidget(self.stats_view)
        self._stack.addWidget(self.reminders_view)
        self._stack.addWidget(self.settings_view)
        self._stack.addWidget(self.memory_view)
        self._stack.addWidget(self.tasks_view)
        self._stack.addWidget(self.briefing_card)
        self._stack.setCurrentWidget(self._chat_page)

        self._apply_size_constraints()
        self.apply_theme(palette)
        self._render_messages()

    @property
    def metrics(self) -> PanelMetrics:
        """Current computed UI metrics derived from config scale."""
        return self._metrics

    @property
    def is_mini_mode(self) -> bool:
        """Return True when panel is collapsed to single-line mini input bar."""
        return self._mini_mode

    def _apply_size_constraints(self) -> None:
        m = self._metrics
        self._resizing_by_user = False
        if self._mini_mode:
            self._header_bar.hide()
            self._search_pill.hide()
            self._chat_view.hide()
            self._chips_wrap.hide()
            self._size_grip.hide()
            self._stack.setCurrentWidget(self._chat_page)
            self.setMinimumSize(m.mini_width, m.mini_height)
            self.setMaximumSize(PANEL_MAX_WIDTH, m.mini_height + 28)
            self.resize(m.mini_width, m.mini_height)
        else:
            self._header_bar.show()
            self._chat_view.show()
            if self._all_suggestions and not any(msg["role"] == "user" for msg in self._messages):
                self._chips_wrap.show()
            self._size_grip.show()
            self.setMinimumSize(PANEL_MIN_WIDTH, PANEL_MIN_HEIGHT)
            self.setMaximumSize(PANEL_MAX_WIDTH, PANEL_MAX_HEIGHT)
            w, h = clamp_panel_size(*self._full_size)
            self._full_size = (w, h)
            self.resize(w, h)
        self._resizing_by_user = True

    def set_mini_mode(self, enabled: bool) -> None:
        """Collapse panel into single-line mini input bar or restore full panel."""
        target = bool(enabled)
        if target == self._mini_mode:
            return
        self._mini_mode = target
        self._apply_size_constraints()
        self._mini_btn.setIcon(_create_mini_icon(self._palette.text_muted, self._mini_mode))
        if self._last_anchor_rect is not None:
            self.anchor_near(self._last_anchor_rect)
        self.mini_mode_changed.emit(self._mini_mode)

    def toggle_mini_mode(self) -> None:
        """Toggle between compact full panel and single-line mini mode."""
        self.set_mini_mode(not self._mini_mode)

    def reset_size(self) -> None:
        """Reset panel size back to scaled default (300x380)."""
        self._full_size = clamp_panel_size(
            round(PANEL_DEFAULT_WIDTH * self._metrics.scale),
            round(PANEL_DEFAULT_HEIGHT * self._metrics.scale),
        )
        if self._mini_mode:
            self.set_mini_mode(False)
        else:
            self.resize(*self._full_size)
        if self._last_anchor_rect is not None:
            self.anchor_near(self._last_anchor_rect)
        self.size_changed.emit(*self._full_size)

    def _show_panel_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        new_act = menu.addAction("New chat")
        copy_act = menu.addAction("Copy last reply")
        briefing_act = menu.addAction("Daily briefing")
        tasks_act = menu.addAction("Tasks & notes")
        memory_act = menu.addAction("Memory")
        settings_act = menu.addAction("Settings")
        mini_act = menu.addAction("Exit mini mode" if self._mini_mode else "Mini mode")
        reset_act = menu.addAction("Reset size")
        menu.addSeparator()
        close_act = menu.addAction("Close")

        chosen = menu.exec(global_pos)
        if chosen == new_act:
            self.new_chat_requested.emit()
        elif chosen == copy_act:
            self.copy_last_reply()
        elif chosen == briefing_act:
            self._on_briefing_chip_or_btn()
        elif chosen == tasks_act:
            self.show_tasks()
        elif chosen == memory_act:
            self.show_memory()
        elif chosen == settings_act:
            self.show_settings()
        elif chosen == mini_act:
            self.toggle_mini_mode()
        elif chosen == reset_act:
            self.reset_size()
        elif chosen == close_act:
            self.hide()

    def _sync_input_height(self) -> None:
        doc = self._input.document()
        if doc is None:
            return
        lines = max(1, min(3, int(doc.blockCount())))
        if self._input.toPlainText().strip() == "":
            lines = 1
        target_h = min(
            self._metrics.input_max_height,
            max(self._metrics.input_min_height, 14 + lines * (self._metrics.font_size + 5)),
        )
        if self._input.height() != target_h:
            self._input.setFixedHeight(target_h)
            if self._mini_mode:
                self.resize(self.width(), max(self._metrics.mini_height, target_h + self._metrics.outer_margin * 2 + 2))

    def show_stats(self) -> None:
        """Switch the panel to the embedded resource stats card."""
        if self._mini_mode:
            self.set_mini_mode(False)
        self._stack.setCurrentWidget(self.stats_view)

    def show_reminders(self) -> None:
        """Switch the panel to the embedded wellness & reminders view."""
        if self._mini_mode:
            self.set_mini_mode(False)
        self._stack.setCurrentWidget(self.reminders_view)

    def show_settings(self) -> None:
        """Switch the panel to the embedded Settings view."""
        if self._mini_mode:
            self.set_mini_mode(False)
        self._stack.setCurrentWidget(self.settings_view)

    def show_memory(self) -> None:
        """Switch the panel to the embedded Memory view."""
        if self._mini_mode:
            self.set_mini_mode(False)
        self._stack.setCurrentWidget(self.memory_view)

    def show_tasks(self) -> None:
        """Switch the panel to the embedded Tasks & Notes view."""
        if self._mini_mode:
            self.set_mini_mode(False)
        self._stack.setCurrentWidget(self.tasks_view)

    def show_briefing(self) -> None:
        """Switch the panel to the embedded Daily Briefing card."""
        if self._mini_mode:
            self.set_mini_mode(False)
        self._stack.setCurrentWidget(self.briefing_card)

    def _on_briefing_chip_or_btn(self) -> None:
        self.briefing_chip_clicked.emit()
        self.show_briefing()

    def set_tasks_badge(self, count: int) -> None:
        """Show compact open due-today/overdue counter badge on the Tasks header button."""
        n = max(0, int(count))
        if n == 0:
            self._tasks_badge.clear()
            self._tasks_badge.hide()
            self._tasks_btn.setToolTip("Tasks & notes")
        else:
            self._tasks_badge.setText("9+" if n > 9 else str(n))
            self._tasks_badge.show()
            self._tasks_badge.raise_()
            self._tasks_btn.setToolTip(f"Tasks & notes ({n} due/overdue)")

    def show_chat(self) -> None:
        """Switch the panel back to the chat transcript view."""
        self._stack.setCurrentWidget(self._chat_page)

    def is_stats_visible(self) -> bool:
        """Return True when the panel is visible and showing the stats card."""
        return self.isVisible() and self._stack.currentWidget() is self.stats_view

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply light or dark stylesheet and scaled icon buttons."""
        self._palette = palette
        self._root.setStyleSheet(build_panel_stylesheet(palette, self._metrics))
        self._stats_btn.setIcon(_create_stats_icon(palette.accent))
        self._reminders_btn.setIcon(_create_reminders_icon(palette.text_muted))
        self._briefing_btn.setIcon(_create_briefing_icon(palette.text_muted))
        self._tasks_btn.setIcon(_create_tasks_icon(palette.text_muted))
        self._tasks_badge.setStyleSheet(
            f"background: {palette.accent}; color: {palette.accent_text}; "
            "border-radius: 6px; font-size: 8px; font-weight: 700;"
        )
        self._memory_btn.setIcon(_create_memory_icon(palette.text_muted))
        self._settings_btn.setIcon(_create_settings_icon(palette.text_muted))
        self._mini_btn.setIcon(_create_mini_icon(palette.text_muted, self._mini_mode))
        self._close_btn.setIcon(_create_close_icon(palette.text_muted))
        self._send_btn.setIcon(_create_send_icon(palette.user_text))
        self._stop_btn.setIcon(_create_stop_icon("#ffffff"))
        self.stats_view.apply_theme(palette)
        self.reminders_view.apply_theme(palette)
        self.settings_view.apply_theme(palette)
        self.memory_view.apply_theme(palette)
        self.tasks_view.apply_theme(palette)
        self.briefing_card.apply_theme(palette)
        self.permission_card.apply_theme(palette)
        self._render_messages()

    def set_always_on_top(self, always_on_top: bool) -> None:
        """Update always-on-top window flag."""
        was_visible = self.isVisible()
        self.setWindowFlags(get_panel_window_flags(always_on_top))
        if was_visible:
            self.show()

    def anchor_near(self, char_rect: QRect) -> None:
        """Position panel beside/above/under the character within screen bounds."""
        self._last_anchor_rect = QRect(char_rect)
        screen = QApplication.screenAt(char_rect.center()) or QApplication.primaryScreen()
        bounds = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

        x, y = compute_panel_position(
            (char_rect.x(), char_rect.y(), char_rect.width(), char_rect.height()),
            (self.width(), self.height()),
            (bounds.x(), bounds.y(), bounds.width(), bounds.height()),
            mini_mode=self._mini_mode,
        )
        self.move(QPoint(x, y))

    def set_status_text(self, text: str) -> None:
        """Store model/RAM/status text in header tooltip and status label."""
        self._status_label.setText(text)
        self._title_label.setToolTip(f"{self._persona_name} — {text}" if text else self._persona_name)

    def clear_chat(self) -> None:
        """Clear displayed messages and search pill."""
        self._messages.clear()
        self._code_blocks.clear()
        self._streaming_text = ""
        self._streaming_sources = []
        self._search_pill.hide()
        self._clear_chips()
        self._render_messages()

    def _clear_chips(self) -> None:
        self._all_suggestions = []
        self._chips_expanded = False
        self._rebuild_chip_rows()
        self._chips_wrap.hide()

    def _rebuild_chip_rows(self) -> None:
        while self._chips_vlayout.count():
            item = self._chips_vlayout.takeAt(0)
            sub = item.layout() if item is not None else None
            if sub is not None:
                while sub.count():
                    child = sub.takeAt(0)
                    w = child.widget() if child is not None else None
                    if w is not None:
                        w.deleteLater()
        if not self._all_suggestions:
            return

        labels = list(self._all_suggestions)
        max_rows = 2
        row_budget = max(180, self.width() - self._metrics.outer_margin * 2 - 12)
        rows: list[list[str]] = [[]]
        used_w = 0
        hidden_count = 0

        for idx, label in enumerate(labels):
            est_w = max(48, len(label) * 7 + 18)
            if used_w + est_w > row_budget and rows[-1]:
                if len(rows) < max_rows:
                    rows.append([])
                    used_w = 0
                elif not self._chips_expanded:
                    hidden_count = len(labels) - idx
                    break
                else:
                    rows.append([])
                    used_w = 0
            rows[-1].append(label)
            used_w += est_w + 4

        if hidden_count > 0 and rows[-1]:
            # Reserve slot on second row for "..." toggle chip
            rows[-1].append("...")

        for row_labels in rows:
            hl = QHBoxLayout()
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setSpacing(4)
            for lbl in row_labels:
                if lbl == "...":
                    more_btn = QPushButton("...", self._chips_wrap)
                    more_btn.setObjectName("ChipMoreBtn")
                    more_btn.setToolTip("Show more suggestions")
                    more_btn.clicked.connect(self._expand_chips)
                    hl.addWidget(more_btn)
                else:
                    btn = QPushButton(lbl, self._chips_wrap)
                    btn.setObjectName("ChipBtn")
                    if self._task_chip_label and lbl == self._task_chip_label:
                        btn.setToolTip("Open Tasks & Notes")
                        btn.clicked.connect(self.show_tasks)
                    elif self._briefing_chip_label and lbl == self._briefing_chip_label:
                        btn.setToolTip("Open Daily Briefing")
                        btn.clicked.connect(self._on_briefing_chip_or_btn)
                    else:
                        btn.setToolTip(f"Send: {lbl}")
                        btn.clicked.connect(lambda _c=False, text=lbl: self._submit_suggestion(text))
                    hl.addWidget(btn)
            hl.addStretch(1)
            self._chips_vlayout.addLayout(hl)

    def _expand_chips(self) -> None:
        self._chips_expanded = True
        self._rebuild_chip_rows()

    def show_greeting(
        self,
        greeting_text: str,
        suggestions: list[str],
        *,
        task_chip_label: str | None = None,
        briefing_chip_label: str | None = None,
    ) -> None:
        """Display UI-only startup greeting and compact clickable suggestion chips."""
        if self._messages:
            return
        self._messages.append(
            {
                "role": "assistant",
                "content": greeting_text,
                "sources": [],
                "sources_expanded": False,
                "ui_only": True,
            }
        )
        self._task_chip_label = task_chip_label
        self._briefing_chip_label = briefing_chip_label
        self._all_suggestions = list(suggestions)
        self._chips_expanded = False
        self._rebuild_chip_rows()
        if self._all_suggestions and not self._mini_mode:
            self._chips_wrap.show()
        self._render_messages()

    def _submit_suggestion(self, text: str) -> None:
        if self._is_streaming:
            return
        self._clear_chips()
        self.add_user_message(text)
        self.set_streaming(True)
        self.message_submitted.emit(text)

    def _on_submit(self) -> None:
        if self._is_streaming:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        self._input.clear()
        self._sync_input_height()
        self._clear_chips()
        self.add_user_message(text)
        self.set_streaming(True)
        self.message_submitted.emit(text)

    def add_user_message(self, text: str) -> None:
        """Append a user bubble to the transcript."""
        self._messages.append(
            {"role": "user", "content": text, "sources": [], "sources_expanded": False}
        )
        self._streaming_text = ""
        self._streaming_sources = []
        self._search_pill.hide()
        self._render_messages()

    def set_search_status(self, message: str) -> None:
        """Show the search status pill."""
        self._search_pill.setText(message)
        if not self._mini_mode:
            self._search_pill.show()

    def append_token(self, token: str) -> None:
        """Append a streamed response chunk and refresh transcript."""
        self._streaming_text += token
        if not self._mini_mode:
            self._render_messages()

    def set_sources(self, sources: list[dict[str, str]]) -> None:
        """Attach clickable source links to the current response (collapsed by default)."""
        self._streaming_sources = list(sources)
        if not self._mini_mode:
            self._render_messages()

    def finish_turn(self, cancelled: bool = False) -> str:
        """Commit streamed reply into message history and stop streaming UI."""
        reply = self._streaming_text
        if reply:
            self._messages.append(
                {
                    "role": "assistant",
                    "content": reply,
                    "sources": list(self._streaming_sources),
                    "sources_expanded": False,
                }
            )
        elif cancelled:
            self._messages.append(
                {
                    "role": "assistant",
                    "content": "(Stopped)",
                    "sources": [],
                    "sources_expanded": False,
                }
            )
        self._streaming_text = ""
        self._streaming_sources = []
        self._search_pill.hide()
        self.set_streaming(False)
        self._render_messages()
        return reply

    def show_error(self, message: str) -> None:
        """Display an error message in the transcript and stop streaming."""
        self._messages.append(
            {"role": "error", "content": message, "sources": [], "sources_expanded": False}
        )
        self._streaming_text = ""
        self._streaming_sources = []
        self._search_pill.hide()
        self.set_streaming(False)
        self._render_messages()

    def set_streaming(self, active: bool) -> None:
        """Toggle round Send vs Stop icon buttons."""
        self._is_streaming = active
        self._send_btn.setVisible(not active)
        self._stop_btn.setVisible(active)

    def copy_last_reply(self) -> None:
        """Copy the latest assistant message to the system clipboard."""
        for msg in reversed(self._messages):
            if msg["role"] == "assistant" and msg["content"]:
                clipboard = QApplication.clipboard()
                if clipboard is not None:
                    clipboard.setText(msg["content"])
                return

    def _on_anchor_clicked(self, url: Any) -> None:
        href = url.toString()
        if href.startswith("sources:"):
            try:
                idx = int(href.split(":", 1)[1])
                if 0 <= idx < len(self._messages):
                    self._messages[idx]["sources_expanded"] = not bool(
                        self._messages[idx].get("sources_expanded", False)
                    )
                    self._render_messages()
            except ValueError:
                pass
            return

        if href.startswith("copy:"):
            try:
                cidx = int(href.split(":", 1)[1])
                if 0 <= cidx < len(self._code_blocks):
                    clipboard = QApplication.clipboard()
                    if clipboard is not None:
                        clipboard.setText(self._code_blocks[cidx])
            except ValueError:
                pass
            return

        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(url)

    def _format_rich_text(self, text: str) -> str:
        """Format plain prose + fenced code blocks cleanly without heavy dependencies."""
        p = self._palette
        m = self._metrics
        parts: list[str] = []
        last_pos = 0

        for match in _FENCED_CODE_RE.finditer(text):
            before = text[last_pos : match.start()]
            if before:
                parts.append(html.escape(before).replace("\n", "<br>"))

            lang = html.escape(match.group(1).strip() or "code")
            raw_code = match.group(2)
            cidx = len(self._code_blocks)
            self._code_blocks.append(raw_code)
            safe_code = html.escape(raw_code)
            parts.append(
                f"<div style='margin:4px 0; background:{p.bg}; border:1px solid {p.border}; "
                f"border-radius:6px; padding:4px 6px;'>"
                f"<table width='100%' cellspacing='0' cellpadding='0'><tr>"
                f"<td style='font-size:10px; color:{p.text_muted};'>{lang}</td>"
                f"<td align='right'><a href='copy:{cidx}' title='Copy code' "
                f"style='color:{p.accent}; text-decoration:none; font-size:11px;'>&#x2398;</a></td>"
                f"</tr></table>"
                f"<pre style='margin:2px 0 0 0; font-family:monospace; font-size:{m.code_font_size}px; "
                f"white-space:pre; overflow-x:auto;'>{safe_code}</pre></div>"
            )
            last_pos = match.end()

        tail = text[last_pos:]
        if tail:
            parts.append(html.escape(tail).replace("\n", "<br>"))
        return "".join(parts)

    def _render_messages(self) -> None:
        p = self._palette
        m = self._metrics
        self._code_blocks.clear()

        if not self._messages and not self._streaming_text:
            self._chat_view.setHtml(
                f"<div style='color:{p.text_muted}; padding:14px 8px; text-align:center; "
                f"font-size:{m.chip_font_size}px; line-height:1.35;'>"
                f"<b>Hi, I'm {html.escape(self._persona_name)}</b><br>"
                "Ask anything or click a tip."
                "</div>"
            )
            return

        blocks: list[str] = []
        items = list(self._messages)
        if self._streaming_text:
            items.append(
                {
                    "role": "assistant",
                    "content": self._streaming_text,
                    "sources": self._streaming_sources,
                    "sources_expanded": False,
                }
            )

        pad_style = f"{m.bubble_pad_y}px {m.bubble_pad_x}px"
        base_style = f"font-size:{m.font_size}px; line-height:1.35;"

        for idx, msg in enumerate(items):
            if msg["role"] == "user":
                safe_text = html.escape(msg["content"]).replace("\n", "<br>")
                blocks.append(
                    f"<table width='100%' cellspacing='0' cellpadding='0' "
                    f"style='margin:{m.message_spacing // 2}px 0;'><tr>"
                    f"<td width='15%'></td>"
                    f"<td align='right'><div style='background:{p.user_bubble}; color:{p.user_text}; "
                    f"padding:{pad_style}; border-radius:{m.bubble_radius}px; {base_style}'>"
                    f"{safe_text}</div></td>"
                    f"</tr></table>"
                )
            elif msg["role"] == "error":
                safe_text = html.escape(msg["content"]).replace("\n", "<br>")
                blocks.append(
                    f"<div style='margin:{m.message_spacing // 2}px 0; color:{p.error_orange}; "
                    f"{base_style}'><b>Error:</b> {safe_text}</div>"
                )
            else:
                body_html = self._format_rich_text(msg["content"])
                src_html = ""
                sources = msg.get("sources") or []
                if sources:
                    count = len(sources)
                    expanded = bool(msg.get("sources_expanded", False))
                    if idx < len(self._messages):
                        arrow = "▾" if expanded else "▸"
                        toggle_link = (
                            f"<a href='sources:{idx}' style='color:{p.accent}; text-decoration:none;'>"
                            f"{arrow} Sources ({count})</a>"
                        )
                    else:
                        toggle_link = f"Sources ({count})"

                    links_html = ""
                    if expanded:
                        links = []
                        for s_idx, src in enumerate(sources, start=1):
                            url = html.escape(src.get("url", ""))
                            title = html.escape(src.get("title", url))
                            links.append(
                                f"<a href='{url}' style='color:{p.accent};'>[{s_idx}] {title}</a>"
                            )
                        links_html = "<div style='margin-top:2px;'>" + "<br>".join(links) + "</div>"

                    src_html = (
                        f"<div style='margin-top:4px; font-size:{m.source_font_size}px; "
                        f"color:{p.text_muted};'>{toggle_link}{links_html}</div>"
                    )

                blocks.append(
                    f"<table width='100%' cellspacing='0' cellpadding='0' "
                    f"style='margin:{m.message_spacing // 2}px 0;'><tr>"
                    f"<td><div style='background:{p.assistant_bubble}; color:{p.text}; "
                    f"padding:{pad_style}; border-radius:{m.bubble_radius}px; {base_style}'>"
                    f"{body_html}{src_html}</div></td>"
                    f"<td width='15%'></td>"
                    f"</tr></table>"
                )

        self._chat_view.setHtml("".join(blocks))
        sb = self._chat_view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        # Never rebuild message HTML on resize; only record new full size when dragged cleanly.
        if self._resizing_by_user and not self._mini_mode:
            w, h = clamp_panel_size(self.width(), self.height())
            if (w, h) != self._full_size:
                self._full_size = (w, h)
                self.size_changed.emit(w, h)

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.ActivationChange and self._unfocused_opacity < 1.0:
            self.setWindowOpacity(1.0 if self.isActiveWindow() else self._unfocused_opacity)
        super().changeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event: Any) -> None:
        self.closed.emit()
        super().hideEvent(event)
