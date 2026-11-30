"""OS-specific helpers for desktop window flags, Dock/taskbar hiding, and reduce-motion."""

from __future__ import annotations

import subprocess
import sys
from typing import Any


def configure_os_app_behavior() -> None:
    """Apply OS-specific desktop app settings (macOS accessory policy / Windows DPI)."""
    if sys.platform == "darwin":
        # Hide Dock icon clutter if PyObjC/AppKit is present; safe no-op otherwise.
        try:
            import AppKit

            ns_app = AppKit.NSApplication.sharedApplication()
            ns_app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
        except Exception:
            pass
    elif sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def is_os_reduce_motion_enabled() -> bool:
    """Detect whether the OS accessibility 'reduce motion' setting is enabled."""
    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(
                ["defaults", "read", "com.apple.universalaccess", "reduceMotion"],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            return out in {"1", "true", "TRUE"}
        except Exception:
            return False

    if sys.platform == "win32":
        try:
            import ctypes

            enabled = ctypes.c_int(1)
            # SPI_GETCLIENTAREAANIMATION = 0x1042
            ok = ctypes.windll.user32.SystemParametersInfoW(
                0x1042, 0, ctypes.byref(enabled), 0
            )
            if ok:
                return enabled.value == 0
        except Exception:
            return False

    return False


def get_character_window_flags(always_on_top: bool = True) -> Any:
    """Return Qt window flags for a frameless transparent character window."""
    from PySide6.QtCore import Qt

    flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
    if always_on_top:
        flags |= Qt.WindowType.WindowStaysOnTopHint
    if sys.platform == "darwin":
        flags |= Qt.WindowType.NoDropShadowWindowHint
    return flags


def get_panel_window_flags(always_on_top: bool = True) -> Any:
    """Return Qt window flags for the anchored compact chat panel."""
    from PySide6.QtCore import Qt

    flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
    if always_on_top:
        flags |= Qt.WindowType.WindowStaysOnTopHint
    return flags
