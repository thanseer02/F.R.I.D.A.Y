"""OS-specific helpers for desktop window flags, Dock/taskbar hiding, and reduce-motion."""

from __future__ import annotations

from collections.abc import Callable
import os
import signal
import socket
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


def stop_process_by_pid(pid: int, *, timeout_seconds: float = 3.0) -> bool:
    """Stop an existing process by PID (SIGTERM/terminate, then kill fallback).

    Returns True if the target process is no longer running (or does not exist).
    """
    if pid <= 0 or pid == os.getpid():
        return False

    try:
        import psutil
    except ImportError:
        return False

    try:
        proc = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return True
    except psutil.Error:
        return False

    try:
        proc.terminate()
    except psutil.NoSuchProcess:
        return True
    except psutil.AccessDenied:
        return False

    try:
        proc.wait(timeout=timeout_seconds)
        return True
    except psutil.NoSuchProcess:
        return True
    except psutil.TimeoutExpired:
        try:
            proc.kill()
            proc.wait(timeout=2.0)
            return True
        except psutil.NoSuchProcess:
            return True
        except psutil.Error:
            return False
    except psutil.Error:
        return False


def install_qt_signal_wakeup(qt_app: Any) -> Callable[[], None]:
    """Wake a Qt event loop cleanly on SIGINT/SIGTERM with zero polling timers.

    Returns a cleanup callable that restores prior signal handlers and closes sockets.
    """
    from PySide6.QtCore import QSocketNotifier

    try:
        rsock, wsock = socket.socketpair()
        rsock.setblocking(False)
        wsock.setblocking(False)
    except OSError:
        return lambda: None

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    prev_wakeup_fd = -1

    try:
        prev_wakeup_fd = signal.set_wakeup_fd(wsock.fileno(), warn_on_full_buffer=False)
        signal.signal(signal.SIGINT, lambda _s, _f: None)
        signal.signal(signal.SIGTERM, lambda _s, _f: None)
    except (ValueError, OSError):
        rsock.close()
        wsock.close()
        return lambda: None

    notifier = QSocketNotifier(rsock.fileno(), QSocketNotifier.Type.Read, qt_app)

    def _on_signal_byte() -> None:
        notifier.setEnabled(False)
        try:
            rsock.recv(1024)
        except OSError:
            pass
        qt_app.quit()

    notifier.activated.connect(_on_signal_byte)

    def _cleanup() -> None:
        try:
            notifier.setEnabled(False)
        except RuntimeError:
            pass
        try:
            signal.set_wakeup_fd(prev_wakeup_fd)
        except (ValueError, OSError):
            pass
        try:
            signal.signal(signal.SIGINT, prev_sigint)
            signal.signal(signal.SIGTERM, prev_sigterm)
        except (ValueError, OSError):
            pass
        for sock in (rsock, wsock):
            try:
                sock.close()
            except OSError:
                pass

    return _cleanup
