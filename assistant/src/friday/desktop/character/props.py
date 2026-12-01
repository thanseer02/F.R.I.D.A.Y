"""Pre-built vector QPainterPaths for small props held or displayed by Friday."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

PROP_NAMES: tuple[str, ...] = (
    "water_bottle",
    "magnifier",
    "notepad",
    "checkmark",
    "heart",
    "sparkle",
    "z_letters",
    "question_mark",
    "light_bulb",
    "coffee_cup",
    "sun",
    "sunglasses",
    "umbrella",
)


class PropRenderer:
    """Pre-builds and draws small vector props with zero per-frame allocations."""

    def __init__(self, unit: float, accent: QColor, text_color: QColor) -> None:
        self._unit = 1.0
        self._paths: dict[str, QPainterPath] = {}
        self._secondary: dict[str, QPainterPath] = {}
        self._pen = QPen()
        self._thin_pen = QPen()
        self._text_pen = QPen()
        self._accent = QColor(accent)
        self._fill_soft = QColor(accent)
        self._water_blue = QColor("#4FC3F7")
        self._heart_red = QColor("#FF6B8B")
        self._gold = QColor("#FFD54F")
        self._white = QColor("#FFFFFF")
        self.rebuild(unit, accent, text_color)

    def rebuild(self, unit: float, accent: QColor, text_color: QColor) -> None:
        """Rebuild cached prop QPainterPaths once per resize or theme change."""
        self._unit = max(8.0, float(unit))
        s = self._unit
        self._accent = QColor(accent)
        self._fill_soft = QColor(accent.red(), accent.green(), accent.blue(), 70)
        self._pen = QPen(accent, max(1.4, s * 0.13), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        self._thin_pen = QPen(accent, max(1.1, s * 0.10), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        self._text_pen = QPen(text_color, max(1.3, s * 0.12), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

        self._paths = {}
        self._secondary = {}

        # 1. water_bottle: tall rounded bottle + cap
        wb = QPainterPath()
        wb.addRoundedRect(QRectF(-s * 0.32, -s * 0.45, s * 0.64, s * 1.05), s * 0.18, s * 0.18)
        wb.addRoundedRect(QRectF(-s * 0.18, -s * 0.72, s * 0.36, s * 0.28), s * 0.08, s * 0.08)
        self._paths["water_bottle"] = wb
        wb_water = QPainterPath()
        wb_water.addRoundedRect(QRectF(-s * 0.24, -s * 0.02, s * 0.48, s * 0.54), s * 0.10, s * 0.10)
        self._secondary["water_bottle"] = wb_water

        # 2. magnifier: circular lens + diagonal handle
        mag = QPainterPath()
        mag.addEllipse(QRectF(-s * 0.52, -s * 0.52, s * 0.78, s * 0.78))
        mag.moveTo(s * 0.16, s * 0.16)
        mag.lineTo(s * 0.58, s * 0.58)
        self._paths["magnifier"] = mag

        # 3. notepad: vertical card + ruled lines
        pad = QPainterPath()
        pad.addRoundedRect(QRectF(-s * 0.44, -s * 0.56, s * 0.88, s * 1.12), s * 0.12, s * 0.12)
        self._paths["notepad"] = pad
        pad_lines = QPainterPath()
        for ry in (-s * 0.22, 0.0, s * 0.22):
            pad_lines.moveTo(-s * 0.24, ry)
            pad_lines.lineTo(s * 0.24, ry)
        self._secondary["notepad"] = pad_lines

        # 4. checkmark
        chk = QPainterPath()
        chk.moveTo(-s * 0.48, s * 0.02)
        chk.lineTo(-s * 0.12, s * 0.40)
        chk.lineTo(s * 0.52, -s * 0.38)
        self._paths["checkmark"] = chk

        # 5. heart
        hrt = QPainterPath()
        hrt.moveTo(0.0, s * 0.45)
        hrt.cubicTo(-s * 0.78, -s * 0.05, -s * 0.46, -s * 0.62, 0.0, -s * 0.22)
        hrt.cubicTo(s * 0.46, -s * 0.62, s * 0.78, -s * 0.05, 0.0, s * 0.45)
        self._paths["heart"] = hrt

        # 6. sparkle (4-point star)
        spk = QPainterPath()
        spk.moveTo(0.0, -s * 0.62)
        spk.quadTo(s * 0.08, -s * 0.08, s * 0.62, 0.0)
        spk.quadTo(s * 0.08, s * 0.08, 0.0, s * 0.62)
        spk.quadTo(-s * 0.08, s * 0.08, -s * 0.62, 0.0)
        spk.quadTo(-s * 0.08, -s * 0.08, 0.0, -s * 0.62)
        self._paths["sparkle"] = spk

        # 7. z_letters (double Z strokes)
        zl = QPainterPath()
        # lower z
        zl.moveTo(-s * 0.36, -s * 0.10)
        zl.lineTo(s * 0.02, -s * 0.10)
        zl.lineTo(-s * 0.36, s * 0.32)
        zl.lineTo(s * 0.04, s * 0.32)
        # upper Z
        zl.moveTo(s * 0.02, -s * 0.56)
        zl.lineTo(s * 0.50, -s * 0.56)
        zl.lineTo(s * 0.02, -s * 0.06)
        zl.lineTo(s * 0.52, -s * 0.06)
        self._paths["z_letters"] = zl

        # 8. question_mark
        qm = QPainterPath()
        qm.moveTo(-s * 0.24, -s * 0.28)
        qm.cubicTo(-s * 0.24, -s * 0.62, s * 0.34, -s * 0.62, s * 0.30, -s * 0.22)
        qm.cubicTo(s * 0.26, 0.0, 0.0, s * 0.02, 0.0, s * 0.24)
        self._paths["question_mark"] = qm
        qm_dot = QPainterPath()
        qm_dot.addEllipse(QRectF(-s * 0.09, s * 0.42, s * 0.18, s * 0.18))
        self._secondary["question_mark"] = qm_dot

        # 9. light_bulb
        lb = QPainterPath()
        lb.addEllipse(QRectF(-s * 0.42, -s * 0.58, s * 0.84, s * 0.80))
        lb.addRoundedRect(QRectF(-s * 0.20, s * 0.18, s * 0.40, s * 0.32), s * 0.08, s * 0.08)
        self._paths["light_bulb"] = lb
        lb_rays = QPainterPath()
        for deg in (-140, -90, -40):
            rad = math.radians(deg)
            lb_rays.moveTo(math.cos(rad) * s * 0.55, -s * 0.18 + math.sin(rad) * s * 0.55)
            lb_rays.lineTo(math.cos(rad) * s * 0.78, -s * 0.18 + math.sin(rad) * s * 0.78)
        self._secondary["light_bulb"] = lb_rays

        # 10. coffee_cup
        cup = QPainterPath()
        cup.addRoundedRect(QRectF(-s * 0.42, -s * 0.22, s * 0.76, s * 0.72), s * 0.14, s * 0.14)
        cup.addEllipse(QRectF(s * 0.24, -s * 0.08, s * 0.30, s * 0.38))
        self._paths["coffee_cup"] = cup
        steam = QPainterPath()
        steam.moveTo(-s * 0.18, -s * 0.32)
        steam.quadTo(-s * 0.30, -s * 0.48, -s * 0.12, -s * 0.62)
        steam.moveTo(s * 0.12, -s * 0.32)
        steam.quadTo(0.0, -s * 0.48, s * 0.18, -s * 0.62)
        self._secondary["coffee_cup"] = steam

        # 11. sun (golden disc + rays)
        sun_disc = QPainterPath()
        sun_disc.addEllipse(QRectF(-s * 0.32, -s * 0.32, s * 0.64, s * 0.64))
        self._paths["sun"] = sun_disc
        sun_rays = QPainterPath()
        for idx in range(8):
            ang = math.radians(idx * 45)
            sun_rays.moveTo(math.cos(ang) * s * 0.44, math.sin(ang) * s * 0.44)
            sun_rays.lineTo(math.cos(ang) * s * 0.66, math.sin(ang) * s * 0.66)
        self._secondary["sun"] = sun_rays

        # 12. sunglasses (two rounded dark lenses + bridge)
        sg = QPainterPath()
        sg.addRoundedRect(QRectF(-s * 0.56, -s * 0.20, s * 0.46, s * 0.34), s * 0.12, s * 0.12)
        sg.addRoundedRect(QRectF(s * 0.10, -s * 0.20, s * 0.46, s * 0.34), s * 0.12, s * 0.12)
        self._paths["sunglasses"] = sg
        sg_bridge = QPainterPath()
        sg_bridge.moveTo(-s * 0.10, -s * 0.06)
        sg_bridge.lineTo(s * 0.10, -s * 0.06)
        self._secondary["sunglasses"] = sg_bridge

        # 13. umbrella (dome canopy + J-handle)
        umb = QPainterPath()
        umb.moveTo(-s * 0.62, 0.0)
        umb.quadTo(0.0, -s * 0.78, s * 0.62, 0.0)
        umb.closeSubpath()
        self._paths["umbrella"] = umb
        umb_handle = QPainterPath()
        umb_handle.moveTo(0.0, 0.0)
        umb_handle.lineTo(0.0, s * 0.52)
        umb_handle.quadTo(s * 0.14, s * 0.68, s * 0.24, s * 0.50)
        self._secondary["umbrella"] = umb_handle

    def draw(self, painter: QPainter, name: str, pos: QPointF, *, scale: float = 1.0) -> None:
        """Draw cached prop ``name`` centered at ``pos`` without creating Qt objects."""
        path = self._paths.get(name)
        if path is None:
            return

        painter.save()
        painter.translate(pos)
        if scale != 1.0:
            painter.scale(scale, scale)

        if name == "water_bottle":
            painter.setBrush(self._white)
            painter.setPen(self._thin_pen)
            painter.drawPath(path)
            painter.setBrush(self._water_blue)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(self._secondary["water_bottle"])
        elif name == "magnifier":
            painter.setBrush(self._fill_soft)
            painter.setPen(self._pen)
            painter.drawPath(path)
        elif name == "notepad":
            painter.setBrush(self._white)
            painter.setPen(self._thin_pen)
            painter.drawPath(path)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(self._thin_pen)
            painter.drawPath(self._secondary["notepad"])
        elif name in {"checkmark", "question_mark", "z_letters"}:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(self._pen if name != "z_letters" else self._text_pen)
            painter.drawPath(path)
            sec = self._secondary.get(name)
            if sec is not None:
                painter.setBrush(self._accent)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawPath(sec)
        elif name == "heart":
            painter.setBrush(self._heart_red)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(path)
        elif name in {"sparkle", "light_bulb"}:
            painter.setBrush(self._gold)
            painter.setPen(self._thin_pen if name == "light_bulb" else Qt.PenStyle.NoPen)
            painter.drawPath(path)
            sec = self._secondary.get(name)
            if sec is not None:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(self._thin_pen)
                painter.drawPath(sec)
        elif name == "coffee_cup":
            painter.setBrush(self._white)
            painter.setPen(self._thin_pen)
            painter.drawPath(path)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(self._thin_pen)
            painter.drawPath(self._secondary["coffee_cup"])
        elif name == "sun":
            painter.setBrush(self._gold)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(path)
            painter.setPen(QPen(self._gold, max(1.4, self._unit * 0.12), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPath(self._secondary["sun"])
        elif name == "sunglasses":
            painter.setBrush(self._text_pen.color())
            painter.setPen(self._thin_pen)
            painter.drawPath(path)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self._secondary["sunglasses"])
        elif name == "umbrella":
            painter.setBrush(self._water_blue)
            painter.setPen(self._thin_pen)
            painter.drawPath(path)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(self._text_pen)
            painter.drawPath(self._secondary["umbrella"])

        painter.restore()
