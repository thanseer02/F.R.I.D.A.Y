"""Render Friday's vector character into assets/friday.png, friday.ico, and friday.icns."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication


def render_character_icon(size: int = 1024) -> QImage:
    """Render a crisp square Friday orb icon at ``size`` x ``size`` px."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    cx = size / 2.0
    cy = size / 2.0
    r = size * 0.42

    # Soft outer glow
    glow = QRadialGradient(cx, cy, r * 1.15)
    glow.setColorAt(0.70, QColor(56, 189, 248, 90))
    glow.setColorAt(1.0, QColor(56, 189, 248, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(glow)
    p.drawEllipse(QRectF(cx - r * 1.15, cy - r * 1.15, r * 2.30, r * 2.30))

    # Orb body
    body_grad = QLinearGradient(cx, cy - r, cx, cy + r)
    body_grad.setColorAt(0.0, QColor("#23324a"))
    body_grad.setColorAt(1.0, QColor("#0d1523"))
    p.setBrush(body_grad)
    p.setPen(QPen(QColor("#38bdf8"), max(2.0, size * 0.025)))
    p.drawEllipse(QRectF(cx - r, cy - r, r * 2.0, r * 2.0))

    # Visor
    vw = r * 1.24
    vh = r * 0.64
    visor = QPainterPath()
    visor.addRoundedRect(QRectF(cx - vw / 2.0, cy - vh * 0.46, vw, vh), vh * 0.48, vh * 0.48)
    p.setBrush(QColor("#060a11"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPath(visor)

    # Expressive eyes & warm smile
    eye_r = r * 0.13
    eye_y = cy - r * 0.08
    p.setBrush(QColor("#38bdf8"))
    p.drawEllipse(QPointF(cx - r * 0.28, eye_y), eye_r, eye_r * 1.1)
    p.drawEllipse(QPointF(cx + r * 0.28, eye_y), eye_r, eye_r * 1.1)

    smile = QPainterPath()
    smile.moveTo(cx - r * 0.22, cy + r * 0.08)
    smile.quadTo(cx, cy + r * 0.24, cx + r * 0.22, cy + r * 0.08)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#38bdf8"), max(2.0, size * 0.022), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawPath(smile)

    p.end()
    return img


def write_ico(base_img: QImage, out_path: Path, sizes: tuple[int, ...] = (16, 32, 48, 64, 128, 256)) -> None:
    """Write a multi-resolution PNG-encoded Windows .ico file without external dependencies."""
    png_blobs: list[tuple[int, bytes]] = []
    for sz in sizes:
        scaled = base_img.scaled(sz, sz, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        scaled.save(buf, "PNG")
        png_blobs.append((sz, bytes(buf.data())))

    header = struct.pack("<HHH", 0, 1, len(png_blobs))
    offset = 6 + 16 * len(png_blobs)
    entries = bytearray()
    payload = bytearray()
    for sz, blob in png_blobs:
        w = 0 if sz >= 256 else sz
        h = 0 if sz >= 256 else sz
        entries += struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
        payload += blob

    out_path.write_bytes(header + bytes(entries) + bytes(payload))


def write_icns(base_img: QImage, out_path: Path) -> bool:
    """Create macOS .icns via `iconutil` when running on macOS."""
    if sys.platform != "darwin" or shutil.which("iconutil") is None:
        return False
    iconset_specs = [
        ("icon_16x16.png", 16),
        ("icon_16x16@2x.png", 32),
        ("icon_32x32.png", 32),
        ("icon_32x32@2x.png", 64),
        ("icon_128x128.png", 128),
        ("icon_128x128@2x.png", 256),
        ("icon_256x256.png", 256),
        ("icon_256x256@2x.png", 512),
        ("icon_512x512.png", 512),
        ("icon_512x512@2x.png", 1024),
    ]
    with tempfile.TemporaryDirectory() as td:
        iconset_dir = Path(td) / "friday.iconset"
        iconset_dir.mkdir(parents=True, exist_ok=True)
        for fname, sz in iconset_specs:
            scaled = base_img.scaled(sz, sz, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            scaled.save(str(iconset_dir / fname), "PNG")
        try:
            subprocess.run(
                ["iconutil", "-c", "icns", str(iconset_dir), "-o", str(out_path)],
                check=True,
                stderr=subprocess.DEVNULL,
            )
            return True
        except subprocess.CalledProcessError:
            return False


def main() -> int:
    QApplication.instance() or QApplication([])
    assets_dir = Path(__file__).resolve().parent
    assets_dir.mkdir(parents=True, exist_ok=True)

    master = render_character_icon(1024)
    png_path = assets_dir / "friday.png"
    ico_path = assets_dir / "friday.ico"
    icns_path = assets_dir / "friday.icns"

    master.save(str(png_path), "PNG")
    write_ico(master, ico_path)
    icns_ok = write_icns(master, icns_path)
    print(f"Generated {png_path.name}, {ico_path.name}" + (f", {icns_path.name}" if icns_ok else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
