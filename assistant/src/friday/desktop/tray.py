"""System tray icon and menu for Friday desktop (vector-drawn icon, no image assets)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from friday.desktop.theme import ThemePalette


def create_tray_icon(palette: ThemePalette) -> QIcon:
    """Paint a crisp 64x64 circular Friday 'F' icon in memory."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(palette.accent))
    painter.drawEllipse(4, 4, 56, 56)

    painter.setPen(QColor("#ffffff"))
    icon_font = QFont(painter.font())
    icon_font.setPointSize(28)
    icon_font.setBold(True)
    painter.setFont(icon_font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "F")
    painter.end()
    return QIcon(pixmap)


class TrayManager(QObject):
    """System tray / macOS menu bar icon with Show/Hide, New chat, and Quit."""

    toggle_requested = Signal()
    new_chat_requested = Signal()
    check_updates_requested = Signal()
    about_requested = Signal()
    quit_requested = Signal()

    def __init__(self, palette: ThemePalette, parent: Any | None = None) -> None:
        super().__init__(parent)
        self._tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        self._tray = QSystemTrayIcon(create_tray_icon(palette), self)
        self._tray.setToolTip("Friday")

        menu = QMenu()
        toggle_action = menu.addAction("Show / Hide")
        toggle_action.triggered.connect(self.toggle_requested.emit)
        new_action = menu.addAction("New chat")
        new_action.triggered.connect(self.new_chat_requested.emit)
        menu.addSeparator()
        updates_action = menu.addAction("Check for updates")
        updates_action.triggered.connect(self.check_updates_requested.emit)
        about_action = menu.addAction("About Friday")
        about_action.triggered.connect(self.about_requested.emit)
        menu.addSeparator()
        quit_action = menu.addAction("Quit")
        quit_action.triggered.connect(self.quit_requested.emit)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_requested.emit()

    def show(self) -> None:
        """Display the tray icon if the OS supports a system tray."""
        if self._tray is not None:
            self._tray.show()

    def hide(self) -> None:
        """Hide the tray icon cleanly."""
        if self._tray is not None:
            self._tray.hide()
