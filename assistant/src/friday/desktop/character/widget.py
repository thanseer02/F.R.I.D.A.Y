"""Frameless transparent animated Friday character widget with cached QPixmap & vector parts."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QCursor,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from friday.desktop.animator import CharacterAnimator, CharacterState
from friday.desktop.character.face import FaceRenderer
from friday.desktop.character.hands import HandsRenderer
from friday.desktop.character.poses import Pose
from friday.desktop.character.props import PropRenderer
from friday.desktop.theme import ThemePalette
from friday.platform.desktop import get_character_window_flags


def build_static_orb_pixmap(
    width: int,
    height: int,
    char_size: int,
    palette: ThemePalette,
    *,
    is_error: bool = False,
) -> QPixmap:
    """Render static shadow, orb body gradient, border, and visor once onto a QPixmap."""
    pix = QPixmap(width, height)
    pix.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    cx = width / 2.0
    cy = height / 2.0
    r = char_size * 0.44  # slightly inset inside 136x136 so both hands fit with zero clipping

    shadow_grad = QRadialGradient(cx, cy + r * 0.96, r * 0.85)
    shadow_grad.setColorAt(0.0, QColor(0, 0, 0, 80))
    shadow_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(shadow_grad)
    painter.drawEllipse(QRectF(cx - r * 0.78, cy + r * 0.72, r * 1.56, r * 0.42))

    accent = QColor(palette.error_orange if is_error else palette.accent)
    body_grad = QLinearGradient(cx, cy - r, cx, cy + r)
    body_grad.setColorAt(0.0, QColor(palette.orb_top))
    body_grad.setColorAt(1.0, QColor(palette.orb_bottom))

    body_path = QPainterPath()
    body_path.addEllipse(QRectF(cx - r, cy - r, r * 2.0, r * 2.0))
    painter.setBrush(body_grad)
    painter.setPen(QPen(accent, 1.8))
    painter.drawPath(body_path)

    vw = r * 1.24
    vh = r * 0.64
    visor_path = QPainterPath()
    visor_path.addRoundedRect(
        QRectF(cx - vw / 2.0, cy - vh * 0.46, vw, vh),
        vh * 0.48,
        vh * 0.48,
    )
    painter.setBrush(QColor(palette.visor_bg))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(visor_path)
    painter.end()
    return pix


def paint_character_pose(
    painter: QPainter,
    *,
    width: int,
    height: int,
    char_size: int,
    pose: Pose,
    palette: ThemePalette,
    orb_pixmap: QPixmap,
    glow_grad: QRadialGradient,
    face_renderer: FaceRenderer,
    hands_renderer: HandsRenderer,
    prop_renderer: PropRenderer,
    center_pt: QPointF,
    floating_prop_pt: QPointF,
    orbit_dot_pen_brush_color: QColor,
    glow_intensity: float = 0.55,
    shake_x: float = 0.0,
    orbit_angle: float = 0.0,
    show_thinking_dots: bool = False,
    is_error: bool = False,
    expressions_enabled: bool = True,
    hands_enabled: bool = True,
    reduced_opacity: float = 1.0,
) -> None:
    """Paint the cached orb + dynamic face, hands, and prop with zero heap allocations."""
    cx = width / 2.0
    cy = height / 2.0
    r = char_size * 0.44

    painter.save()
    if reduced_opacity < 1.0:
        painter.setOpacity(reduced_opacity)

    painter.translate(
        shake_x * 6.0 + pose.body_offset_x * r * 0.35,
        pose.body_offset_y * r * 0.35,
    )
    if abs(pose.body_tilt) > 0.05:
        painter.translate(cx, cy)
        painter.rotate(pose.body_tilt)
        painter.translate(-cx, -cy)

    # Outer glow halo
    painter.save()
    painter.setOpacity((0.28 + 0.62 * glow_intensity) * reduced_opacity)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(glow_grad)
    painter.drawEllipse(QRectF(cx - r - 12.0, cy - r - 12.0, (r + 12.0) * 2.0, (r + 12.0) * 2.0))
    painter.restore()

    # Cached static orb body + visor + shadow
    painter.drawPixmap(0, 0, orb_pixmap)

    # Dynamic face inside visor
    center_pt.setX(cx)
    center_pt.setY(cy)
    face_renderer.draw(
        painter,
        pose.face,
        center_pt,
        is_error=is_error,
        expressions_enabled=expressions_enabled,
    )

    # Thinking orbiting dots
    if show_thinking_dots:
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(orbit_dot_pen_brush_color)
        orbit_r = r + 6.0
        for idx in range(3):
            ang = orbit_angle + idx * (2.0 * math.pi / 3.0)
            dx = cx + math.cos(ang) * orbit_r
            dy = cy + math.sin(ang) * orbit_r
            painter.drawEllipse(QRectF(dx - 2.6, dy - 2.6, 5.2, 5.2))
        painter.restore()

    # Two expressive hands + held props
    if hands_enabled:
        hands_renderer.draw_hand(
            painter,
            pose.left_hand,
            center_pt,
            is_left=True,
            prop_renderer=prop_renderer,
            accent_override=orbit_dot_pen_brush_color,
        )
        hands_renderer.draw_hand(
            painter,
            pose.right_hand,
            center_pt,
            is_left=False,
            prop_renderer=prop_renderer,
            accent_override=orbit_dot_pen_brush_color,
        )

    # Floating expression prop (sparkle, question_mark, light_bulb, z_letters, heart, checkmark)
    if pose.floating_prop and expressions_enabled:
        floating_prop_pt.setX(cx + r * 0.88)
        floating_prop_pt.setY(cy - r * 0.88)
        prop_renderer.draw(painter, pose.floating_prop, floating_prop_pt)

    painter.restore()


class CharacterWidget(QWidget):
    """Floating vector robot orb supporting expressive faces, two hands, drag, blink, glance, sleep, and menu."""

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

        # Timers: NO continuous timer during IDLE / TIRED / SLEEPING!
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)  # <= 30 FPS active clock
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._blink_timer = QTimer(self)
        self._blink_timer.setSingleShot(True)
        self._blink_timer.timeout.connect(self._on_blink_start)

        self._blink_end_timer = QTimer(self)
        self._blink_end_timer.setSingleShot(True)
        self._blink_end_timer.timeout.connect(self._on_blink_end)

        self._glance_timer = QTimer(self)
        self._glance_timer.setSingleShot(True)
        self._glance_timer.timeout.connect(self._on_glance_start)

        self._glance_end_timer = QTimer(self)
        self._glance_end_timer.setSingleShot(True)
        self._glance_end_timer.timeout.connect(self._on_glance_end)

        self._tired_timer = QTimer(self)
        self._tired_timer.setSingleShot(True)
        self._tired_timer.timeout.connect(self._on_tired_timeout)

        self._sleep_timer = QTimer(self)
        self._sleep_timer.setSingleShot(True)
        self._sleep_timer.timeout.connect(self._on_sleep_timeout)

        # Pre-built pixmaps, gradients, renderers, and reusable point structs (zero per-frame allocations)
        r = self._char_size * 0.44
        accent = QColor(self._palette.accent)
        error_col = QColor(self._palette.error_orange)
        body_col = QColor(self._palette.orb_top)
        text_col = QColor(self._palette.text_muted)

        self._orb_pixmap_normal = QPixmap()
        self._orb_pixmap_error = QPixmap()
        self._glow_grad_normal = QRadialGradient()
        self._glow_grad_error = QRadialGradient()
        self._accent_color = accent
        self._error_color = error_col
        self._center_pt = QPointF()
        self._prop_pt = QPointF()

        self._prop_renderer = PropRenderer(r * 0.30, accent, text_col)
        self._face_renderer = FaceRenderer(r, accent, error_col)
        self._hands_renderer = HandsRenderer(r, body_col, accent)
        self._rebuild_caches()

        self._restore_or_place_initial()
        self._schedule_blink()
        self._schedule_glance()
        self._reset_sleep_timer()

    def _rebuild_caches(self) -> None:
        """Pre-compute QPixmap caches, QPainterPaths, and gradients once per size/theme change."""
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = self._char_size * 0.44

        accent = QColor(self._palette.accent)
        error_col = QColor(self._palette.error_orange)
        body_col = QColor(self._palette.orb_top)
        text_col = QColor(self._palette.text_muted)
        self._accent_color = accent
        self._error_color = error_col

        self._orb_pixmap_normal = build_static_orb_pixmap(
            self.width(), self.height(), self._char_size, self._palette, is_error=False
        )
        self._orb_pixmap_error = build_static_orb_pixmap(
            self.width(), self.height(), self._char_size, self._palette, is_error=True
        )

        self._glow_grad_normal = QRadialGradient(cx, cy, r + self._pad * 0.85)
        self._glow_grad_normal.setColorAt(0.62, QColor(accent.red(), accent.green(), accent.blue(), 110))
        self._glow_grad_normal.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))

        self._glow_grad_error = QRadialGradient(cx, cy, r + self._pad * 0.85)
        self._glow_grad_error.setColorAt(0.62, QColor(error_col.red(), error_col.green(), error_col.blue(), 115))
        self._glow_grad_error.setColorAt(1.0, QColor(error_col.red(), error_col.green(), error_col.blue(), 0))

        self._prop_renderer.rebuild(r * 0.30, accent, text_col)
        self._face_renderer.rebuild(r, accent, error_col)
        self._hands_renderer.rebuild(r, body_col, accent)

    def apply_theme(self, palette: ThemePalette) -> None:
        """Update cached pixmaps and colors for light/dark theme."""
        self._palette = palette
        self._rebuild_caches()
        self.update()

    def set_state(
        self,
        state: CharacterState,
        *,
        error_message: str = "",
        pose_name: str | None = None,
    ) -> None:
        """Transition animator state and start/stop timers appropriately."""
        changed = self.animator.transition_to(
            state,
            error_message=error_message,
            pose_name=pose_name,
        )
        self._sync_timers()
        if changed:
            self.update()

    def notify_token(self, token_text: str = "") -> None:
        """Notify animator that a streamed token batch arrived."""
        self.animator.on_token(token_text)
        self._sync_timers()
        if self.animator.reduce_motion:
            self.update()

    def set_paused(self, paused: bool) -> None:
        """Pause/resume all animations and single-shot timers."""
        self.animator.set_paused(paused)
        if paused:
            self._anim_timer.stop()
            self._blink_timer.stop()
            self._blink_end_timer.stop()
            self._glance_timer.stop()
            self._glance_end_timer.stop()
            self._tired_timer.stop()
            self._sleep_timer.stop()
        else:
            self._sync_timers()
            self._schedule_blink()
            self._schedule_glance()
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
            self._tired_timer.stop()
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

    def _schedule_glance(self) -> None:
        if self.animator.paused or self.animator.reduce_motion:
            return
        delay_ms = int(self.animator.next_glance_delay_seconds() * 1000)
        self._glance_timer.start(delay_ms)

    def _on_glance_start(self) -> None:
        if self.animator.start_glance():
            self.update()
            self._glance_end_timer.start(int(self.animator.glance_duration * 1000))
        else:
            self._schedule_glance()

    def _on_glance_end(self) -> None:
        if self.animator.end_glance():
            self.update()
        self._schedule_glance()

    def _reset_sleep_timer(self) -> None:
        if self.animator.paused or self.animator.state != CharacterState.IDLE:
            return
        sleep_ms = int(self.animator.sleep_after_seconds * 1000)
        tired_ms = max(5000, int(sleep_ms * 0.70))
        if sleep_ms > 10000:
            self._tired_timer.start(tired_ms)
        self._sleep_timer.start(sleep_ms)

    def _on_tired_timeout(self) -> None:
        if self.animator.state == CharacterState.IDLE:
            self.animator.transition_to(CharacterState.TIRED)
            self._anim_timer.stop()
            self.update()

    def _on_sleep_timeout(self) -> None:
        if self.animator.state in {CharacterState.IDLE, CharacterState.TIRED}:
            self.set_state(CharacterState.SLEEPING)

    def wake_up(self) -> None:
        """Wake character from TIRED or SLEEPING back to IDLE."""
        if self.animator.state in {CharacterState.SLEEPING, CharacterState.TIRED}:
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
        char_pose = self.animator.compute_pose()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        is_error = char_pose.state == CharacterState.ERROR
        paint_character_pose(
            painter,
            width=self.width(),
            height=self.height(),
            char_size=self._char_size,
            pose=char_pose.pose,
            palette=self._palette,
            orb_pixmap=self._orb_pixmap_error if is_error else self._orb_pixmap_normal,
            glow_grad=self._glow_grad_error if is_error else self._glow_grad_normal,
            face_renderer=self._face_renderer,
            hands_renderer=self._hands_renderer,
            prop_renderer=self._prop_renderer,
            center_pt=self._center_pt,
            floating_prop_pt=self._prop_pt,
            orbit_dot_pen_brush_color=self._error_color if is_error else self._accent_color,
            glow_intensity=char_pose.glow_intensity,
            shake_x=char_pose.shake_x,
            orbit_angle=char_pose.orbit_angle,
            show_thinking_dots=char_pose.state == CharacterState.THINKING,
            is_error=is_error,
            expressions_enabled=self.animator.expressions_enabled,
            hands_enabled=self.animator.hands_enabled,
        )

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
                if not self._drag_moved:
                    self._drag_moved = True
                    self.set_state(CharacterState.DRAG)
            if self._drag_moved:
                clamped = self._clamp_to_screen(global_pt - self._drag_offset)
                self.move(clamped)
                self.position_changed.emit()
            event.accept()
            return

        if self.animator.state in {CharacterState.HOVER, CharacterState.IDLE}:
            local = event.position()
            nx = (local.x() - self.width() / 2.0) / (self.width() / 2.0)
            ny = (local.y() - self.height() / 2.0) / (self.height() / 2.0)
            self.animator.set_cursor_offset(nx, ny)
            if self.animator.state == CharacterState.HOVER:
                self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            was_drag = self._drag_moved
            self._dragging = False
            self._drag_moved = False
            if was_drag:
                self._save_position()
                if self.animator.state == CharacterState.DRAG:
                    self.set_state(CharacterState.IDLE)
            else:
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self._drag_moved = False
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
