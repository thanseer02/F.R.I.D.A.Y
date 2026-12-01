"""Debug gallery window showing every named Friday pose (`friday desktop --poses`)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from friday.core.config import load_config
from friday.desktop.character.face import FaceRenderer
from friday.desktop.character.hands import HandsRenderer
from friday.desktop.character.poses import POSES, Pose
from friday.desktop.character.props import PropRenderer
from friday.desktop.character.widget import build_static_orb_pixmap, paint_character_pose
from friday.desktop.theme import ThemePalette, resolve_theme
from friday.platform.desktop import install_qt_signal_wakeup


class PosePreviewTile(QFrame):
    """Single tile rendering one named Pose cleanly onto an orb + label."""

    def __init__(
        self,
        pose: Pose,
        palette: ThemePalette,
        *,
        tile_size: int = 124,
        char_size: int = 80,
    ) -> None:
        super().__init__()
        self._pose = pose
        self._palette = palette
        self._canvas_size = tile_size
        self._char_size = char_size
        self.setFixedSize(tile_size + 16, tile_size + 36)
        self.setStyleSheet(
            f"QFrame {{ background-color: {palette.surface}; "
            f"border: 1px solid {palette.border}; border-radius: 12px; }}"
        )

        is_error = pose.name == "error"
        r = char_size * 0.44
        accent = QColor(palette.accent)
        error_col = QColor(palette.error_orange)
        body_col = QColor(palette.orb_top)
        text_col = QColor(palette.text_muted)

        self._accent = error_col if is_error else accent
        self._orb_pix = build_static_orb_pixmap(
            tile_size, tile_size, char_size, palette, is_error=is_error
        )
        self._glow = QRadialGradient(tile_size / 2.0, tile_size / 2.0, r + 16.0)
        self._glow.setColorAt(
            0.62, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 110)
        )
        self._glow.setColorAt(
            1.0, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 0)
        )
        self._face_renderer = FaceRenderer(r, accent, error_col)
        self._hands_renderer = HandsRenderer(r, body_col, accent)
        self._prop_renderer = PropRenderer(r * 0.30, accent, text_col)
        self._center_pt = QPointF()
        self._prop_pt = QPointF()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, tile_size + 4, 8, 6)
        lbl = QLabel(pose.name, self)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet(f"color: {palette.text}; font-size: 11px; font-weight: 600; border: none;")
        layout.addWidget(lbl)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.translate(8, 4)
        paint_character_pose(
            painter,
            width=self._canvas_size,
            height=self._canvas_size,
            char_size=self._char_size,
            pose=self._pose,
            palette=self._palette,
            orb_pixmap=self._orb_pix,
            glow_grad=self._glow,
            face_renderer=self._face_renderer,
            hands_renderer=self._hands_renderer,
            prop_renderer=self._prop_renderer,
            center_pt=self._center_pt,
            floating_prop_pt=self._prop_pt,
            orbit_dot_pen_brush_color=self._accent,
            glow_intensity=0.65,
            is_error=self._pose.name == "error",
            expressions_enabled=True,
            hands_enabled=True,
        )


class PosesGalleryWindow(QWidget):
    """Scrollable gallery displaying all named Friday expressions and gestures."""

    def __init__(self, palette: ThemePalette) -> None:
        super().__init__()
        self.setWindowTitle("Friday — Pose Gallery")
        self.resize(780, 620)
        self.setStyleSheet(f"background-color: {palette.bg}; color: {palette.text};")

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        header = QLabel(f"Friday Poses & Expressions ({len(POSES)} poses)", self)
        header.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {palette.text};")
        root.addWidget(header)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        container = QWidget()
        grid = QGridLayout(container)
        grid.setSpacing(10)

        cols = 5
        for idx, pose in enumerate(POSES.values()):
            tile = PosePreviewTile(pose, palette)
            grid.addWidget(tile, idx // cols, idx % cols)

        scroll.setWidget(container)
        root.addWidget(scroll)


def launch_poses_gallery(config_path=None) -> int:
    """Open the pose review gallery window (`friday desktop --poses`)."""
    cfg = load_config(user_config_path=config_path)
    qt_app = QApplication.instance() or QApplication([])
    cleanup_signals = install_qt_signal_wakeup(qt_app)
    palette = resolve_theme(cfg.desktop.theme, qt_app)
    win = PosesGalleryWindow(palette)
    win.show()
    try:
        return int(qt_app.exec())
    finally:
        cleanup_signals()
