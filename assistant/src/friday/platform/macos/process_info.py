"""macOS process, foreground-app, DND, and browser-tab helpers (no shell=True)."""

from __future__ import annotations

import subprocess


def list_running_apps() -> list[str]:
    """Return lowercase names of running macOS GUI/background apps."""
    try:
        res = subprocess.run(
            ["osascript", "-e", 'tell application "System Events" to get name of every process'],
            shell=False,
            capture_output=True,
            text=True,
            timeout=3.0,
        )
        if res.returncode == 0 and res.stdout.strip():
            return [p.strip().lower() for p in res.stdout.split(",") if p.strip()]
    except Exception:
        pass
    return []


def foreground_app() -> str:
    """Return the frontmost macOS application name (lowercase) or ''."""
    try:
        res = subprocess.run(
            ["osascript", "-e", 'tell application "System Events" to get name of first application process whose frontmost is true'],
            shell=False,
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if res.returncode == 0:
            return res.stdout.strip().lower()
    except Exception:
        pass
    return ""


def is_macos_dnd_enabled() -> bool:
    """Best-effort macOS Focus/Do Not Disturb check."""
    try:
        res = subprocess.run(
            ["defaults", "read", "com.apple.controlcenter", "NSStatusItem Visible FocusModes"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        return res.returncode == 0 and res.stdout.strip() == "1"
    except Exception:
        return False


def open_browser_tab_urls() -> set[str]:
    """Return open tab URLs from Safari, Chrome, or Brave on macOS (best-effort)."""
    urls: set[str] = set()
    scripts = [
        'tell application "Google Chrome" to get URL of every tab of every window',
        'tell application "Brave Browser" to get URL of every tab of every window',
        'tell application "Safari" to get URL of every tab of every window',
    ]
    for script in scripts:
        try:
            res = subprocess.run(
                ["osascript", "-e", script],
                shell=False,
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if res.returncode == 0 and res.stdout.strip():
                for part in res.stdout.split(","):
                    clean = part.strip()
                    if clean.startswith(("http://", "https://")):
                        urls.add(clean.rstrip("/").lower())
        except Exception:
            continue
    return urls


def open_url_os(url: str) -> bool:
    try:
        res = subprocess.run(["open", url], shell=False, capture_output=True, timeout=3.0)
        return res.returncode == 0
    except Exception:
        return False
