"""Expressive face parameters, blending, clamping, and pre-cached QPainter rendering."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

VALID_EYE_SHAPES = frozenset(
    {"round", "happy_arc", "narrow", "wide", "worried", "heart", "wink_left", "wink_right"}
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


@dataclass(frozen=True, slots=True)
class FaceParams:
    """Normalized parameters controlling Friday's facial expression."""

    eye_open: float = 1.0         # 0.0 (closed) .. 1.0 (open)
    eye_shape: str = "round"      # round | happy_arc | narrow | wide | worried | heart | wink_left | wink_right
    pupil_x: float = 0.0          # -1.0 .. 1.0
    pupil_y: float = 0.0          # -1.0 .. 1.0
    brow_angle_left: float = 0.0  # -35 .. 35 deg
    brow_angle_right: float = 0.0 # -35 .. 35 deg
    brow_height: float = 0.0      # -1.0 .. 1.0
    mouth_curve: float = 0.25     # -1.0 frown .. 1.0 smile
    mouth_open: float = 0.0       # 0.0 .. 1.0
    mouth_wavy: bool = False
    cheek_blush: float = 0.0      # 0.0 .. 1.0
    tear: bool = False
    sweat: bool = False


def clamp_face_params(face: FaceParams) -> FaceParams:
    """Clamp numeric FaceParams into valid rendering ranges."""
    shape = face.eye_shape if face.eye_shape in VALID_EYE_SHAPES else "round"
    return FaceParams(
        eye_open=_clamp(face.eye_open, 0.0, 1.0),
        eye_shape=shape,
        pupil_x=_clamp(face.pupil_x, -1.0, 1.0),
        pupil_y=_clamp(face.pupil_y, -1.0, 1.0),
        brow_angle_left=_clamp(face.brow_angle_left, -35.0, 35.0),
        brow_angle_right=_clamp(face.brow_angle_right, -35.0, 35.0),
        brow_height=_clamp(face.brow_height, -1.0, 1.0),
        mouth_curve=_clamp(face.mouth_curve, -1.0, 1.0),
        mouth_open=_clamp(face.mouth_open, 0.0, 1.0),
        mouth_wavy=bool(face.mouth_wavy),
        cheek_blush=_clamp(face.cheek_blush, 0.0, 1.0),
        tear=bool(face.tear),
        sweat=bool(face.sweat),
    )


def blend_face_params(a: FaceParams, b: FaceParams, t: float) -> FaceParams:
    """Blend two FaceParams smoothly for ``t`` in [0.0, 1.0]."""
    u = _clamp(t, 0.0, 1.0)
    pick_b = u >= 0.5
    return clamp_face_params(
        FaceParams(
            eye_open=_lerp(a.eye_open, b.eye_open, u),
            eye_shape=b.eye_shape if pick_b else a.eye_shape,
            pupil_x=_lerp(a.pupil_x, b.pupil_x, u),
            pupil_y=_lerp(a.pupil_y, b.pupil_y, u),
            brow_angle_left=_lerp(a.brow_angle_left, b.brow_angle_left, u),
            brow_angle_right=_lerp(a.brow_angle_right, b.brow_angle_right, u),
            brow_height=_lerp(a.brow_height, b.brow_height, u),
            mouth_curve=_lerp(a.mouth_curve, b.mouth_curve, u),
            mouth_open=_lerp(a.mouth_open, b.mouth_open, u),
            mouth_wavy=b.mouth_wavy if pick_b else a.mouth_wavy,
            cheek_blush=_lerp(a.cheek_blush, b.cheek_blush, u),
            tear=b.tear if pick_b else a.tear,
            sweat=b.sweat if pick_b else a.sweat,
        )
    )


class FaceRenderer:
    """Renders Friday's face inside the visor using pre-built QPainterPaths."""

    def __init__(self, radius: float, accent: QColor, error_color: QColor) -> None:
        self._r = 40.0
        self._eye_path = QPainterPath()
        self._pupil_path = QPainterPath()
        self._closed_eye_path = QPainterPath()
        self._happy_arc_path = QPainterPath()
        self._heart_eye_path = QPainterPath()
        self._brow_path = QPainterPath()
        self._smile_arc_path = QPainterPath()
        self._wavy_mouth_path = QPainterPath()
        self._open_mouth_path = QPainterPath()
        self._blush_path = QPainterPath()
        self._drop_path = QPainterPath()

        self._accent = QColor(accent)
        self._error_color = QColor(error_color)
        self._pupil_color = QColor("#0B1622")
        self._blush_color = QColor(255, 118, 150, 145)
        self._heart_color = QColor("#FF6B8B")
        self._sweat_color = QColor("#64B5F6")
        self._line_pen = QPen()
        self._brow_pen = QPen()
        self._mouth_pen = QPen()
        self.rebuild(radius, accent, error_color)

    def rebuild(self, radius: float, accent: QColor, error_color: QColor) -> None:
        """Rebuild all face QPainterPaths once per resize or theme change."""
        r = max(16.0, float(radius))
        self._r = r
        self._accent = QColor(accent)
        self._error_color = QColor(error_color)

        stroke = max(1.6, r * 0.048)
        self._line_pen = QPen(accent, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        self._brow_pen = QPen(accent, max(1.4, r * 0.042), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        self._mouth_pen = QPen(accent, max(1.5, r * 0.045), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

        ew = r * 0.19
        eh = r * 0.23
        self._eye_path = QPainterPath()
        self._eye_path.addEllipse(QRectF(-ew / 2.0, -eh / 2.0, ew, eh))

        pw = ew * 0.44
        self._pupil_path = QPainterPath()
        self._pupil_path.addEllipse(QRectF(-pw / 2.0, -pw / 2.0, pw, pw))

        self._closed_eye_path = QPainterPath()
        self._closed_eye_path.moveTo(-ew * 0.52, 0.0)
        self._closed_eye_path.lineTo(ew * 0.52, 0.0)

        self._happy_arc_path = QPainterPath()
        self._happy_arc_path.moveTo(-ew * 0.52, eh * 0.16)
        self._happy_arc_path.quadTo(0.0, -eh * 0.55, ew * 0.52, eh * 0.16)

        hs = ew * 0.58
        self._heart_eye_path = QPainterPath()
        self._heart_eye_path.moveTo(0.0, hs * 0.52)
        self._heart_eye_path.cubicTo(-hs * 0.9, -hs * 0.08, -hs * 0.52, -hs * 0.68, 0.0, -hs * 0.24)
        self._heart_eye_path.cubicTo(hs * 0.52, -hs * 0.68, hs * 0.9, -hs * 0.08, 0.0, hs * 0.52)

        bw = ew * 1.05
        self._brow_path = QPainterPath()
        self._brow_path.moveTo(-bw * 0.5, 0.0)
        self._brow_path.lineTo(bw * 0.5, 0.0)

        mw = r * 0.34
        self._smile_arc_path = QPainterPath()
        self._smile_arc_path.moveTo(-mw * 0.5, 0.0)
        self._smile_arc_path.quadTo(0.0, r * 0.14, mw * 0.5, 0.0)

        self._wavy_mouth_path = QPainterPath()
        self._wavy_mouth_path.moveTo(-mw * 0.52, 0.0)
        self._wavy_mouth_path.cubicTo(-mw * 0.25, -r * 0.055, -mw * 0.08, r * 0.055, 0.0, 0.0)
        self._wavy_mouth_path.cubicTo(mw * 0.08, -r * 0.055, mw * 0.25, r * 0.055, mw * 0.52, 0.0)

        self._open_mouth_path = QPainterPath()
        self._open_mouth_path.addEllipse(QRectF(-r * 0.12, -r * 0.07, r * 0.24, r * 0.15))

        self._blush_path = QPainterPath()
        self._blush_path.addEllipse(QRectF(-r * 0.11, -r * 0.055, r * 0.22, r * 0.11))

        self._drop_path = QPainterPath()
        self._drop_path.moveTo(0.0, -r * 0.09)
        self._drop_path.cubicTo(r * 0.08, 0.0, r * 0.07, r * 0.10, 0.0, r * 0.10)
        self._drop_path.cubicTo(-r * 0.07, r * 0.10, -r * 0.08, 0.0, 0.0, -r * 0.09)

    def draw(
        self,
        painter: QPainter,
        face: FaceParams,
        center: QPointF,
        *,
        is_error: bool = False,
        expressions_enabled: bool = True,
    ) -> None:
        """Draw eyes, brows, mouth, blush, and sweat/tear onto the visor."""
        r = self._r
        cx = center.x()
        cy = center.y()
        eye_color = self._error_color if is_error else self._accent
        self._line_pen.setColor(eye_color)
        self._brow_pen.setColor(eye_color)
        self._mouth_pen.setColor(eye_color)

        eye_sep = r * 0.27
        eye_y = cy - r * 0.08
        look_dx = face.pupil_x * (r * 0.09)
        look_dy = face.pupil_y * (r * 0.06)

        if not expressions_enabled:
            face = FaceParams(eye_open=face.eye_open, pupil_x=face.pupil_x, pupil_y=face.pupil_y)

        # Cheeks / blush
        if face.cheek_blush > 0.02:
            painter.save()
            painter.setOpacity(min(1.0, face.cheek_blush))
            painter.setBrush(self._blush_color)
            painter.setPen(Qt.PenStyle.NoPen)
            for side in (-1.0, 1.0):
                painter.save()
                painter.translate(cx + side * r * 0.42, cy + r * 0.07)
                painter.drawPath(self._blush_path)
                painter.restore()
            painter.restore()

        # Eyes + brows
        for side in (-1.0, 1.0):
            ex = cx + side * eye_sep
            is_left = side < 0.0

            # Eyebrow
            brow_y = eye_y - r * 0.165 - face.brow_height * (r * 0.055)
            brow_ang = face.brow_angle_left if is_left else face.brow_angle_right
            painter.save()
            painter.translate(ex, brow_y)
            painter.rotate(brow_ang if is_left else -brow_ang)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(self._brow_pen)
            painter.drawPath(self._brow_path)
            painter.restore()

            # Eye
            painter.save()
            painter.translate(ex + look_dx * 0.55, eye_y + look_dy * 0.55)

            wink_closed = (is_left and face.eye_shape == "wink_left") or (
                not is_left and face.eye_shape == "wink_right"
            )
            if wink_closed or (face.eye_shape == "happy_arc" and face.eye_open < 0.7):
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(self._line_pen)
                painter.drawPath(self._happy_arc_path)
            elif face.eye_open <= 0.14:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(self._line_pen)
                painter.drawPath(self._closed_eye_path)
            elif face.eye_shape == "heart":
                painter.setBrush(self._heart_color)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawPath(self._heart_eye_path)
            else:
                sy = face.eye_open
                sx = 1.0
                if face.eye_shape == "wide":
                    sx = 1.15
                    sy = max(sy, 1.08)
                elif face.eye_shape == "narrow":
                    sy *= 0.62
                elif face.eye_shape == "worried":
                    sy *= 0.92
                    painter.rotate(-12.0 if is_left else 12.0)

                painter.save()
                painter.scale(sx, sy)
                painter.setBrush(eye_color)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawPath(self._eye_path)
                painter.restore()

                # Inner pupil highlight for cursor following when eyes are open enough
                if sy >= 0.45:
                    painter.save()
                    painter.translate(look_dx * 0.35, look_dy * 0.35)
                    painter.setBrush(self._pupil_color)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawPath(self._pupil_path)
                    painter.restore()

            painter.restore()

        # Mouth
        mouth_y = cy + r * 0.125
        painter.save()
        painter.translate(cx, mouth_y)
        if face.mouth_open >= 0.25:
            sx = 0.8 + 0.55 * (1.0 if face.mouth_curve > 0.2 else 0.7)
            sy = 0.55 + 0.85 * face.mouth_open
            painter.scale(sx, sy)
            painter.setBrush(eye_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(self._open_mouth_path)
        elif face.mouth_wavy:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(self._mouth_pen)
            painter.drawPath(self._wavy_mouth_path)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(self._mouth_pen)
            curve = face.mouth_curve
            if abs(curve) < 0.08:
                painter.scale(0.85, 0.05)
            else:
                painter.scale(1.0, curve)
            painter.drawPath(self._smile_arc_path)
        painter.restore()

        # Sweat drop / tear flag
        if face.sweat:
            painter.save()
            painter.translate(cx + r * 0.48, eye_y - r * 0.14)
            painter.setBrush(self._sweat_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(self._drop_path)
            painter.restore()

        if face.tear:
            painter.save()
            painter.translate(cx - eye_sep - r * 0.05, eye_y + r * 0.13)
            painter.setBrush(self._sweat_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(self._drop_path)
            painter.restore()
