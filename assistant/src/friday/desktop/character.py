"""Frameless transparent animated Friday character widget drawn with QPainter."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QCursor,
    QFont,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from friday.desktop.animator import CharacterAnimator, CharacterState
from friday.desktop.theme import ThemePalette
from friday.platform.desktop import get_character_window_flags


class CharacterWidget(QWidget):
    """Floating vector robot orb supporting drag, hover, blink, sleep, and menu."""

    clicked = Signal()
    double_clicked = Signal()
    hover_started = Signal()
    new_chat_requested = Signal()
    show_stats_requested = Signal()
    show_reminders_requested = Signal()
    water_log_requested = Signal()
    pause_reminders_requested = Signal(int)  # minutes; -1 means until tomorrow, 0 means resume
    search_toggled = Signal(bool)
    always_on_top_toggled = Signal(bool)
    hide_requested = Signal()
    quit_requested = Signal()
    position_changed = Signal()

    def __init__(
        self,
        *,
        animator: CharacterAnimator,
        palette: ThemePalette,
        character_size: int = 96,
        always_on_top: bool = True,
        web_search_enabled: bool = True,
        position_file: Path | None = None,
        start_position: str = "bottom-right",
    ) -> None:
        super().__init__(None, get_character_window_flags(always_on_top))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setToolTip("Friday — Click to chat, drag to move")

        self.animator = animator
        self._palette = palette
        self._char_size = max(48, int(character_size))
        self._pad = 20
        self._always_on_top = always_on_top
        self._web_search_enabled = web_search_enabled
        self._position_file = position_file
        self._start_position = start_position

        total = self._char_size + self._pad * 2
        self.setFixedSize(total, total)

        # Drag state
        self._dragging = False
        self._drag_moved = False
        self._drag_press_global = QPoint()
        self._drag_offset = QPoint()

        # Timers: NO continuous timer during IDLE / SLEEPING!
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)  # <= 30 FPS active clock
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._blink_timer = QTimer(self)
        self._blink_timer.setSingleShot(True)
        self._blink_timer.timeout.connect(self._on_blink_start)

        self._blink_end_timer = QTimer(self)
        self._blink_end_timer.setSingleShot(True)
        self._blink_end_timer.timeout.connect(self._on_blink_end)

        self._sleep_timer = QTimer(self)
        self._sleep_timer.setSingleShot(True)
        self._sleep_timer.timeout.connect(self._on_sleep_timeout)

        # Cached QPainterPaths & QGradients (zero per-frame heap allocation)
        self._body_path = QPainterPath()
        self._visor_path = QPainterPath()
        self._shadow_grad = QRadialGradient()
        self._body_grad = QLinearGradient()
        self._glow_grad = QRadialGradient()
        self._rebuild_caches()

        self._restore_or_place_initial()
        self._schedule_blink()
        self._reset_sleep_timer()

    def _rebuild_caches(self) -> None:
        """Pre-compute QPainterPaths and gradients once per size/theme change."""
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = self._char_size / 2.0

        self._body_path = QPainterPath()
        self._body_path.addEllipse(QRectF(cx - r, cy - r, r * 2.0, r * 2.0))

        vw = r * 1.24
        vh = r * 0.62
        self._visor_path = QPainterPath()
        self._visor_path.addRoundedRect(
            QRectF(cx - vw / 2.0, cy - vh * 0.45, vw, vh),
            vh * 0.48,
            vh * 0.48,
        )

        self._shadow_grad = QRadialGradient(cx, cy + r * 0.96, r * 0.85)
        self._shadow_grad.setColorAt(0.0, QColor(0, 0, 0, 80))
        self._shadow_grad.setColorAt(1.0, QColor(0, 0, 0, 0))

        self._body_grad = QLinearGradient(cx, cy - r, cx, cy + r)
        self._body_grad.setColorAt(0.0, QColor(self._palette.orb_top))
        self._body_grad.setColorAt(1.0, QColor(self._palette.orb_bottom))

        accent = QColor(self._palette.accent)
        self._glow_grad = QRadialGradient(cx, cy, r + self._pad * 0.85)
        self._glow_grad.setColorAt(0.65, QColor(accent.red(), accent.green(), accent.blue(), 110))
        self._glow_grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))

    def apply_theme(self, palette: ThemePalette) -> None:
        """Update cached gradients for light/dark theme."""
        self._palette = palette
        self._rebuild_caches()
        self.update()

    def set_state(self, state: CharacterState, *, error_message: str = "") -> None:
        """Transition animator state and start/stop timers appropriately."""
        changed = self.animator.transition_to(state, error_message=error_message)
        self._sync_timers()
        if changed:
            self.update()

    def notify_token(self) -> None:
        """Notify animator that a streaming token arrived."""
        self.animator.on_token()
        self._sync_timers()

    def set_paused(self, paused: bool) -> None:
        """Pause/resume all animations and timers (when hidden or screen locked)."""
        self.animator.set_paused(paused)
        if paused:
            self._anim_timer.stop()
            self._blink_timer.stop()
            self._blink_end_timer.stop()
            self._sleep_timer.stop()
        else:
            self._sync_timers()
            self._schedule_blink()
            self._reset_sleep_timer()

    def _sync_timers(self) -> None:
        if self.animator.needs_animation_timer():
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()

        if self.animator.state == CharacterState.IDLE:
            self._reset_sleep_timer()
        else:
            self._sleep_timer.stop()

    def _on_anim_tick(self) -> None:
        keep_running = self.animator.tick(0.033)
        if not keep_running:
            self._anim_timer.stop()
            if self.animator.state == CharacterState.IDLE:
                self._reset_sleep_timer()
        self.update()

    def _schedule_blink(self) -> None:
        if self.animator.paused or self.animator.reduce_motion:
            return
        delay_ms = int(self.animator.next_blink_delay_seconds() * 1000)
        self._blink_timer.start(delay_ms)

    def _on_blink_start(self) -> None:
        if self.animator.start_blink():
            self.update()
            self._blink_end_timer.start(int(self.animator.blink_duration * 1000))
        else:
            self._schedule_blink()

    def _on_blink_end(self) -> None:
        if self.animator.end_blink():
            self.update()
        self._schedule_blink()

    def _reset_sleep_timer(self) -> None:
        if self.animator.paused or self.animator.state != CharacterState.IDLE:
            return
        self._sleep_timer.start(int(self.animator.sleep_after_seconds * 1000))

    def _on_sleep_timeout(self) -> None:
        if self.animator.state == CharacterState.IDLE:
            self.set_state(CharacterState.SLEEPING)

    def wake_up(self) -> None:
        """Wake character from SLEEPING back to IDLE."""
        if self.animator.state == CharacterState.SLEEPING:
            self.set_state(CharacterState.IDLE)
        self._reset_sleep_timer()

    def set_always_on_top(self, always_on_top: bool) -> None:
        """Update always-on-top window flag cleanly."""
        self._always_on_top = always_on_top
        was_visible = self.isVisible()
        self.setWindowFlags(get_character_window_flags(always_on_top))
        if was_visible:
            self.show()

    def _clamp_to_screen(self, pos: QPoint) -> QPoint:
        screen = QApplication.screenAt(pos + QPoint(self.width() // 2, self.height() // 2))
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return pos
        avail = screen.availableGeometry()
        x = max(avail.left(), min(pos.x(), avail.right() - self.width()))
        y = max(avail.top(), min(pos.y(), avail.bottom() - self.height()))
        return QPoint(x, y)

    def _screen_key(self) -> str:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return "default"
        geom = screen.geometry()
        return f"{screen.name()}_{geom.width()}x{geom.height()}"

    def _save_position(self) -> None:
        if self._position_file is None:
            return
        try:
            data: dict[str, list[int]] = {}
            if self._position_file.is_file():
                loaded = json.loads(self._position_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            data[self._screen_key()] = [self.x(), self.y()]
            self._position_file.parent.mkdir(parents=True, exist_ok=True)
            self._position_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _restore_or_place_initial(self) -> None:
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

        if self._position_file is not None and self._position_file.is_file():
            try:
                data = json.loads(self._position_file.read_text(encoding="utf-8"))
                coords = data.get(self._screen_key())
                if isinstance(coords, list) and len(coords) == 2:
                    self.move(self._clamp_to_screen(QPoint(int(coords[0]), int(coords[1]))))
                    return
            except Exception:
                pass

        margin = 24
        pos_name = self._start_position.strip().lower()
        if pos_name == "bottom-left":
            pt = QPoint(avail.left() + margin, avail.bottom() - self.height() - margin)
        elif pos_name == "top-right":
            pt = QPoint(avail.right() - self.width() - margin, avail.top() + margin)
        elif pos_name == "top-left":
            pt = QPoint(avail.left() + margin, avail.top() + margin)
        elif pos_name == "center":
            pt = QPoint(
                avail.center().x() - self.width() // 2,
                avail.center().y() - self.height() // 2,
            )
        else:
            pt = QPoint(
                avail.right() - self.width() - margin,
                avail.bottom() - self.height() - margin,
            )
        self.move(self._clamp_to_screen(pt))

    def paintEvent(self, event: Any) -> None:
        pose = self.animator.compute_pose()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = self._char_size / 2.0

        # Soft ground shadow
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._shadow_grad)
        painter.drawEllipse(QRectF(cx - r * 0.78, cy + r * 0.72, r * 1.56, r * 0.42))

        painter.save()
        painter.translate(pose.shake_x * 6.0 + pose.lean_x * 6.0, pose.bob_y * 12.0)

        # Outer glow halo
        painter.setOpacity(0.3 + 0.7 * pose.glow_intensity)
        painter.setBrush(self._glow_grad)
        painter.drawEllipse(QRectF(cx - r - 12, cy - r - 12, (r + 12) * 2, (r + 12) * 2))
        painter.setOpacity(1.0)

        # Round orb body
        accent = QColor(
            self._palette.error_orange
            if pose.state == CharacterState.ERROR
            else self._palette.accent
        )
        painter.setBrush(self._body_grad)
        painter.setPen(QPen(accent, 1.8))
        painter.drawPath(self._body_path)

        # Visor plate
        painter.setBrush(QColor(self._palette.visor_bg))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(self._visor_path)

        # Eyes
        eye_color = accent
        eye_dx = pose.look_x * (r * 0.14)
        eye_dy = pose.look_y * (r * 0.08)
        eye_sep = r * 0.28
        eye_y = cy - r * 0.07 + eye_dy

        if pose.state == CharacterState.SLEEPING or pose.eye_openness <= 0.12:
            painter.setPen(QPen(eye_color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for side in (-1.0, 1.0):
                ex = cx + side * eye_sep + eye_dx
                painter.drawLine(QPoint(int(ex - 6), int(eye_y)), QPoint(int(ex + 6), int(eye_y)))
        else:
            painter.setBrush(eye_color)
            painter.setPen(Qt.PenStyle.NoPen)
            ew = r * 0.16 * pose.eye_scale
            eh = r * 0.21 * pose.eye_scale * pose.eye_openness
            for side in (-1.0, 1.0):
                ex = cx + side * eye_sep + eye_dx
                painter.drawEllipse(QRectF(ex - ew / 2.0, eye_y - eh / 2.0, ew, eh))

        # Mouth / talking pulse
        if pose.state == CharacterState.TALKING:
            mw = r * (0.28 + 0.16 * pose.talk_pulse)
            mh = max(2.5, r * 0.12 * pose.talk_pulse)
            painter.setBrush(eye_color)
            painter.drawRoundedRect(QRectF(cx - mw / 2.0, cy + r * 0.14, mw, mh), 2.0, 2.0)

        # Hover / greeting small wave fin
        if pose.state in {CharacterState.HOVER, CharacterState.WAVE}:
            painter.save()
            painter.translate(cx + r * 0.92, cy + r * 0.15)
            painter.rotate(math.degrees(pose.wave_angle) - 20.0)
            painter.setBrush(accent)
            painter.drawRoundedRect(QRectF(-3, -12, 6, 14), 3, 3)
            painter.restore()

        # Thinking orbiting dots
        if pose.state == CharacterState.THINKING:
            painter.setBrush(accent)
            orbit_r = r + 7.0
            for idx in range(3):
                ang = pose.orbit_angle + idx * (2.0 * math.pi / 3.0)
                dx = cx + math.cos(ang) * orbit_r
                dy = cy + math.sin(ang) * orbit_r
                painter.drawEllipse(QRectF(dx - 3.0, dy - 3.0, 6.0, 6.0))

        # Searching magnifier + scan line
        if pose.state == CharacterState.SEARCHING:
            mx = cx + (pose.scan_progress - 0.5) * r * 0.7
            my = cy - r * 0.85
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(accent, 2.0))
            painter.drawEllipse(QRectF(mx - 6, my - 6, 12, 12))
            painter.drawLine(int(mx + 4), int(my + 4), int(mx + 9), int(my + 9))

        # Happy sparkles
        if pose.state == CharacterState.HAPPY and pose.sparkle_alpha > 0.05:
            painter.setPen(QPen(accent, 2.0))
            painter.setOpacity(pose.sparkle_alpha)
            for sx, sy in ((cx - r * 0.9, cy - r * 0.7), (cx + r * 0.9, cy - r * 0.6)):
                painter.drawLine(int(sx - 5), int(sy), int(sx + 5), int(sy))
                painter.drawLine(int(sx), int(sy - 5), int(sx), int(sy + 5))
            painter.setOpacity(1.0)

        # Sleeping "z"
        if pose.state == CharacterState.SLEEPING:
            painter.setPen(QPen(QColor(self._palette.text_muted), 1.5))
            painter.setFont(QFont("SansSerif", 10, QFont.Weight.Bold))
            painter.drawText(int(cx + r * 0.55), int(cy - r * 0.65), "z")

        painter.restore()

    def enterEvent(self, event: Any) -> None:
        self.wake_up()
        if self.animator.state == CharacterState.IDLE:
            self.set_state(CharacterState.HOVER)
        self.hover_started.emit()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self.animator.clear_cursor_offset()
        if self.animator.state == CharacterState.HOVER:
            self.set_state(CharacterState.IDLE)
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.wake_up()
            self._dragging = True
            self._drag_moved = False
            self._drag_press_global = event.globalPosition().toPoint()
            self._drag_offset = self._drag_press_global - self.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            global_pt = event.globalPosition().toPoint()
            if (global_pt - self._drag_press_global).manhattanLength() > 5:
                self._drag_moved = True
            if self._drag_moved:
                clamped = self._clamp_to_screen(global_pt - self._drag_offset)
                self.move(clamped)
                self.position_changed.emit()
            event.accept()
            return

        if self.animator.state == CharacterState.HOVER:
            local = event.position()
            nx = (local.x() - self.width() / 2.0) / (self.width() / 2.0)
            ny = (local.y() - self.height() / 2.0) / (self.height() / 2.0)
            self.animator.set_cursor_offset(nx, ny)
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            was_drag = self._drag_moved
            self._dragging = False
            self._drag_moved = False
            if was_drag:
                self._save_position()
            else:
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = QMenu(self)
        new_action = menu.addAction("New chat")
        stats_action = menu.addAction("Show stats")

        wellness_menu = menu.addMenu("Wellness")
        water_action = wellness_menu.addAction("Water log (+1 glass)")
        reminders_action = wellness_menu.addAction("Reminders")
        wellness_menu.addSeparator()
        pause_1h_action = wellness_menu.addAction("Pause reminders for 1 hour")
        pause_tomorrow_action = wellness_menu.addAction("Pause reminders until tomorrow")
        resume_rem_action = wellness_menu.addAction("Resume reminders")

        search_action = menu.addAction("Search on/off")
        search_action.setCheckable(True)
        search_action.setChecked(self._web_search_enabled)

        top_action = menu.addAction("Always on top")
        top_action.setCheckable(True)
        top_action.setChecked(self._always_on_top)

        menu.addSeparator()
        hide_action = menu.addAction("Hide")
        quit_action = menu.addAction("Quit")

        chosen = menu.exec(QCursor.pos())
        if chosen == new_action:
            self.new_chat_requested.emit()
        elif chosen == stats_action:
            self.show_stats_requested.emit()
        elif chosen == water_action:
            self.water_log_requested.emit()
        elif chosen == reminders_action:
            self.show_reminders_requested.emit()
        elif chosen == pause_1h_action:
            self.pause_reminders_requested.emit(60)
        elif chosen == pause_tomorrow_action:
            self.pause_reminders_requested.emit(-1)
        elif chosen == resume_rem_action:
            self.pause_reminders_requested.emit(0)
        elif chosen == search_action:
            self._web_search_enabled = search_action.isChecked()
            self.search_toggled.emit(self._web_search_enabled)
        elif chosen == top_action:
            self._always_on_top = top_action.isChecked()
            self.set_always_on_top(self._always_on_top)
            self.always_on_top_toggled.emit(self._always_on_top)
        elif chosen == hide_action:
            self.hide_requested.emit()
        elif chosen == quit_action:
            self.quit_requested.emit()

    def hideEvent(self, event: Any) -> None:
        self.set_paused(True)
        super().hideEvent(event)

    def showEvent(self, event: Any) -> None:
        self.set_paused(False)
        super().showEvent(event)
