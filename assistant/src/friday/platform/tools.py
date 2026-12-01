"""OS-isolated subprocess-list implementations for safe system tools (macOS & Windows)."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

import psutil


def open_app_os(app_name: str, *, timeout: float = 5.0) -> tuple[bool, str]:
    """Launch an allowlisted application using fixed argument lists (never shell=True)."""
    if sys.platform == "darwin":
        res = subprocess.run(
            ["open", "-a", app_name],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if res.returncode == 0:
            return True, f"Opened {app_name}."
        return False, (res.stderr or res.stdout or f"Could not open {app_name}.").strip()

    if sys.platform == "win32":
        res = subprocess.run(
            ["explorer.exe", app_name],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return (res.returncode in {0, 1}), f"Opened {app_name}."

    return False, "Unsupported OS for open_app."


def open_path_os(resolved_path: Path, *, timeout: float = 5.0) -> tuple[bool, str]:
    """Open an allowlisted folder or file in the OS file manager / default handler."""
    target = str(resolved_path)
    if sys.platform == "darwin":
        res = subprocess.run(
            ["open", target],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, f"Opened {target}." if res.returncode == 0 else (res.stderr or "Open failed.").strip()

    if sys.platform == "win32":
        res = subprocess.run(
            ["explorer.exe", target],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return (res.returncode in {0, 1}), f"Opened {target}."

    return False, "Unsupported OS for open_path."


def get_system_info_os() -> dict[str, Any]:
    """Read battery, disk space, uptime, and Wi-Fi status locally (read-only)."""
    batt = psutil.sensors_battery()
    battery_str = (
        f"{int(round(batt.percent))}% ({'plugged in' if batt.power_plugged else 'on battery'})"
        if batt is not None
        else "N/A"
    )
    disk = shutil.disk_usage(Path.home())
    free_gb = disk.free / (1024 ** 3)
    total_gb = disk.total / (1024 ** 3)
    uptime_sec = max(0, int(time.time() - psutil.boot_time()))
    hours, rem = divmod(uptime_sec, 3600)
    mins, _ = divmod(rem, 60)

    wifi = "unknown"
    if sys.platform == "darwin":
        try:
            res = subprocess.run(
                ["networksetup", "-getairportnetwork", "en0"],
                shell=False,
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if res.returncode == 0 and res.stdout.strip():
                wifi = res.stdout.strip().replace("Current Wi-Fi Network: ", "")
        except Exception:
            pass
    elif sys.platform == "win32":
        try:
            res = subprocess.run(
                ["netsh", "wlan", "show", "interfaces"],
                shell=False,
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            for line in res.stdout.splitlines():
                if "SSID" in line and "BSSID" not in line and ":" in line:
                    wifi = line.split(":", 1)[1].strip()
                    break
        except Exception:
            pass

    return {
        "battery": battery_str,
        "disk": f"{free_gb:.1f} GB free / {total_gb:.1f} GB",
        "uptime": f"{hours}h {mins}m",
        "wifi": wifi,
    }


def set_volume_os(level: int, *, timeout: float = 5.0) -> tuple[bool, str]:
    """Set system output volume (0..100) using fixed OS commands."""
    clamped = max(0, min(100, int(level)))
    if sys.platform == "darwin":
        res = subprocess.run(
            ["osascript", "-e", f"set volume output volume {clamped}"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, f"Volume set to {clamped}%."

    if sys.platform == "win32":
        ps_cmd = (
            "$obj = New-Object -ComObject WScript.Shell; "
            f"1..50 | ForEach-Object {{ $obj.SendKeys([char]174) }}; "
            f"1..{max(0, clamped // 2)} | ForEach-Object {{ $obj.SendKeys([char]175) }}"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, f"Volume set to ~{clamped}%."

    return False, "Unsupported OS for volume."


def set_mute_os(muted: bool, *, timeout: float = 5.0) -> tuple[bool, str]:
    """Mute or unmute system output volume."""
    if sys.platform == "darwin":
        flag = "true" if muted else "false"
        res = subprocess.run(
            ["osascript", "-e", f"set volume output muted {flag}"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, "Muted." if muted else "Unmuted."

    if sys.platform == "win32":
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(New-Object -ComObject WScript.Shell).SendKeys([char]173)"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, "Toggled mute."

    return False, "Unsupported OS for mute."


def clipboard_get_os(*, timeout: float = 5.0) -> tuple[bool, str]:
    """Read plain text from the OS clipboard."""
    if sys.platform == "darwin":
        res = subprocess.run(
            ["pbpaste"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, res.stdout
    if sys.platform == "win32":
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, res.stdout.rstrip("\r\n")
    return False, ""


def clipboard_set_os(text: str, *, timeout: float = 5.0) -> tuple[bool, str]:
    """Write plain text to the OS clipboard."""
    if sys.platform == "darwin":
        res = subprocess.run(
            ["pbcopy"],
            input=text,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, "Copied to clipboard."
    if sys.platform == "win32":
        res = subprocess.run(
            ["clip"],
            input=text,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, "Copied to clipboard."
    return False, "Unsupported OS for clipboard_set."


def screenshot_to_file_os(target_path: Path, *, timeout: float = 5.0) -> tuple[bool, str]:
    """Capture screen to ``target_path`` inside an allowed folder."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        res = subprocess.run(
            ["screencapture", "-x", str(target_path)],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, f"Saved screenshot to {target_path}." if res.returncode == 0 else "Screenshot failed."
    if sys.platform == "win32":
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
            "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
            "$g = [System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
            f"$bmp.Save('{str(target_path)}'); $g.Dispose(); $bmp.Dispose()"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode == 0, f"Saved screenshot to {target_path}." if res.returncode == 0 else "Screenshot failed."
    return False, "Unsupported OS for screenshot."
