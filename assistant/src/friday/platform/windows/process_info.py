"""Windows process and foreground-app helpers (no shell=True)."""

from __future__ import annotations

import subprocess


def list_running_apps() -> list[str]:
    """Return lowercase process names on Windows."""
    try:
        res = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=3.0,
        )
        if res.returncode == 0:
            names: list[str] = []
            for line in res.stdout.splitlines():
                if line.startswith('"'):
                    name = line.split('"', 2)[1].strip().lower()
                    if name:
                        names.append(name)
            return names
    except Exception:
        pass
    return []


def foreground_app() -> str:
    """Best-effort foreground window title/process on Windows."""
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip().lower()
    except Exception:
        return ""


def open_url_os(url: str) -> bool:
    try:
        res = subprocess.run(["cmd", "/c", "start", "", url], shell=False, capture_output=True, timeout=3.0)
        return res.returncode == 0
    except Exception:
        return False
