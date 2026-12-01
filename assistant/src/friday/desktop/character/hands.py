"""Two mitten-style hands: HandParams, blending, clamping, and cached rendering."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

from friday.desktop.character.props import PropRenderer

VALID_FINGER_POSES = frozenset({"open", "fist", "point", "thumbs_up"})


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


@dataclass(frozen=True, slots=True)
class HandParams:
    """Position, pose, rotation, and optional held item for one hand (in body-radius units)."""

    shoulder_x: float = 0.85
    shoulder_y: float = 0.24
    hand_x: float = 0.96
    hand_y: float = 0.30
    finger_pose: str = "open"  # open | fist | point
    rotation: float = 0.0      # degrees
    visible: bool = True
    held_item: str = ""


def clamp_hand_params(hand: HandParams) -> HandParams:
    """Clamp HandParams coordinates and rotation to safe bounds."""
    pose = hand.finger_pose if hand.finger_pose in VALID_FINGER_POSES else "open"
    return HandParams(
        shoulder_x=_clamp(hand.shoulder_x, -1.5, 1.5),
        shoulder_y=_clamp(hand.shoulder_y, -1.5, 1.5),
        hand_x=_clamp(hand.hand_x, -1.65, 1.65),
        hand_y=_clamp(hand.hand_y, -1.65, 1.65),
        finger_pose=pose,
        rotation=_clamp(hand.rotation, -180.0, 180.0),
        visible=bool(hand.visible),
        held_item=str(hand.held_item or ""),
    )


def blend_hand_params(a: HandParams, b: HandParams, t: float) -> HandParams:
    """Interpolate smoothly between two HandParams for ``t`` in [0.0, 1.0]."""
    u = _clamp(t, 0.0, 1.0)
    pick_b = u >= 0.5
    return clamp_hand_params(
        HandParams(
            shoulder_x=_lerp(a.shoulder_x, b.shoulder_x, u),
            shoulder_y=_lerp(a.shoulder_y, b.shoulder_y, u),
            hand_x=_lerp(a.hand_x, b.hand_x, u),
            hand_y=_lerp(a.hand_y, b.hand_y, u),
            finger_pose=b.finger_pose if pick_b else a.finger_pose,
            rotation=_lerp(a.rotation, b.rotation, u),
            visible=b.visible if pick_b else a.visible,
            held_item=b.held_item if pick_b else a.held_item,
        )
    )


def _build_mitten_path(size: float, pose: str) -> QPainterPath:
    """Build one normalized mitten + thumb QPainterPath centered near origin."""
    s = size
    p = QPainterPath()
    if pose == "fist":
        p.addRoundedRect(QRectF(-s * 0.42, -s * 0.40, s * 0.84, s * 0.80), s * 0.34, s * 0.34)
        p.addRoundedRect(QRectF(-s * 0.54, -s * 0.16, s * 0.28, s * 0.34), s * 0.12, s * 0.12)
    elif pose == "point":
        # Rounded palm + upward index/thumb tip
        p.addRoundedRect(QRectF(-s * 0.36, -s * 0.20, s * 0.72, s * 0.68), s * 0.30, s * 0.30)
        p.addRoundedRect(QRectF(-s * 0.16, -s * 0.72, s * 0.32, s * 0.62), s * 0.16, s * 0.16)
        p.addRoundedRect(QRectF(-s * 0.50, -s * 0.06, s * 0.26, s * 0.30), s * 0.12, s * 0.12)
    elif pose == "thumbs_up":
        # Closed fist + raised upright thumb
        p.addRoundedRect(QRectF(-s * 0.40, -s * 0.24, s * 0.80, s * 0.68), s * 0.32, s * 0.32)
        p.addRoundedRect(QRectF(-s * 0.22, -s * 0.78, s * 0.34, s * 0.60), s * 0.16, s * 0.16)
    else:
        # Open rounded mitten with expressive side thumb
        p.addRoundedRect(QRectF(-s * 0.40, -s * 0.48, s * 0.80, s * 0.96), s * 0.38, s * 0.38)
        p.addRoundedRect(QRectF(-s * 0.60, -s * 0.10, s * 0.34, s * 0.40), s * 0.16, s * 0.16)
    return p


class HandsRenderer:
    """Draws Friday's two rounded mitten hands + subtle arms + held props."""

    def __init__(self, radius: float, body_color: QColor, accent: QColor) -> None:
        self._r = 40.0
        self._mitten_paths: dict[str, QPainterPath] = {}
        self._arm_pen = QPen()
        self._outline_pen = QPen()
        self._hand_fill = QColor(body_color)
        self.rebuild(radius, body_color, accent)

    def rebuild(self, radius: float, body_color: QColor, accent: QColor) -> None:
        """Rebuild pre-cached hand paths once per size/theme change."""
        r = max(16.0, float(radius))
        self._r = r
        hand_size = max(7.0, r * 0.25)
        self._hand_fill = QColor(body_color)
        self._arm_pen = QPen(
            QColor(accent.red(), accent.green(), accent.blue(), 170),
            max(2.0, r * 0.065),
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        self._outline_pen = QPen(accent, max(1.3, r * 0.036), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        self._mitten_paths = {
            pose: _build_mitten_path(hand_size, pose) for pose in VALID_FINGER_POSES
        }

    def draw_hand(
        self,
        painter: QPainter,
        hand: HandParams,
        center: QPointF,
        *,
        is_left: bool,
        prop_renderer: PropRenderer | None = None,
        accent_override: QColor | None = None,
    ) -> None:
        """Draw one arm connector, rounded mitten hand, and optional held item."""
        if not hand.visible:
            return

        r = self._r
        sx = center.x() + hand.shoulder_x * r
        sy = center.y() + hand.shoulder_y * r
        hx = center.x() + hand.hand_x * r
        hy = center.y() + hand.hand_y * r

        if accent_override is not None:
            self._outline_pen.setColor(accent_override)
            self._arm_pen.setColor(
                QColor(accent_override.red(), accent_override.green(), accent_override.blue(), 170)
            )

        # Subtle arm link only when hand extends noticeably from body edge
        if (hx - sx) ** 2 + (hy - sy) ** 2 > (r * 0.14) ** 2:
            painter.setPen(self._arm_pen)
            painter.drawLine(QPointF(sx, sy), QPointF(hx, hy))

        path = self._mitten_paths.get(hand.finger_pose) or self._mitten_paths["open"]

        painter.save()
        painter.translate(hx, hy)
        painter.rotate(hand.rotation)
        if is_left:
            painter.scale(-1.0, 1.0)
        painter.setBrush(self._hand_fill)
        painter.setPen(self._outline_pen)
        painter.drawPath(path)
        painter.restore()

        if hand.held_item and prop_renderer is not None:
            prop_pos = QPointF(hx, hy - r * 0.22)
            prop_renderer.draw(painter, hand.held_item, prop_pos)
