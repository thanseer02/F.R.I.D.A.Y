"""OS-isolated autostart management (macOS LaunchAgent / Windows Startup shortcut) and OS user name."""

from __future__ import annotations

from abc import ABC, abstractmethod
import getpass
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

LAUNCH_AGENT_LABEL = "com.friday.desktop"
GENERIC_USERNAMES = {
    "root",
    "admin",
    "administrator",
    "user",
    "system",
    "guest",
    "default",
    "daemon",
    "nobody",
    "unknown",
}


def get_os_user_first_name() -> str:
    """Best-effort OS user first name without blocking or asking in a popup."""
    raw = ""
    if sys.platform == "darwin":
        try:
            import pwd

            gecos = pwd.getpwuid(os.getuid()).pw_gecos
            if gecos:
                raw = gecos.split(",")[0].strip()
        except Exception:
            raw = ""
    elif sys.platform == "win32":
        raw = os.environ.get("USERNAME", "").strip()

    if not raw:
        try:
            raw = getpass.getuser().strip()
        except Exception:
            return ""

    first = raw.replace(".", " ").replace("_", " ").split()[0] if raw.split() else ""
    if len(first) < 2 or first.lower() in GENERIC_USERNAMES:
        return ""
    if not any(ch.isalpha() for ch in first):
        return ""
    return first.capitalize()


def _resolve_friday_command() -> list[str]:
    """Resolve executable command arguments to launch `friday desktop`."""
    sibling_friday = Path(sys.executable).resolve().parent / (
        "friday.exe" if sys.platform == "win32" else "friday"
    )
    if sibling_friday.is_file():
        return [str(sibling_friday), "desktop"]
    which_friday = shutil.which("friday")
    if which_friday:
        return [which_friday, "desktop"]
    return [sys.executable, "-m", "friday.cli.main", "desktop"]


class AutostartManager(ABC):
    """Abstract interface for optional login autostart."""

    @property
    @abstractmethod
    def target_path(self) -> Path:
        """Path to the OS autostart artifact (plist or shortcut)."""
        ...

    @abstractmethod
    def is_enabled(self) -> bool:
        """Return True if login autostart is currently installed."""
        ...

    @abstractmethod
    def enable(self) -> Path:
        """Install login autostart without admin rights and return created path."""
        ...

    @abstractmethod
    def disable(self) -> Path | None:
        """Remove login autostart and return removed path (or None if absent)."""
        ...


class MacOSAutostartManager(AutostartManager):
    """Manages a per-user LaunchAgent plist in ~/Library/LaunchAgents."""

    def __init__(self, launch_agents_dir: Path | None = None) -> None:
        self._dir = launch_agents_dir or (Path.home() / "Library" / "LaunchAgents")

    @property
    def target_path(self) -> Path:
        return self._dir / f"{LAUNCH_AGENT_LABEL}.plist"

    def is_enabled(self) -> bool:
        return self.target_path.is_file()

    def enable(self) -> Path:
        self._dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "Label": LAUNCH_AGENT_LABEL,
            "ProgramArguments": _resolve_friday_command(),
            "RunAtLoad": True,
            "KeepAlive": False,
        }
        with self.target_path.open("wb") as f:
            plistlib.dump(payload, f)
        return self.target_path

    def disable(self) -> Path | None:
        plist_path = self.target_path
        if not plist_path.exists():
            return None
        plist_path.unlink()
        return plist_path


class WindowsAutostartManager(AutostartManager):
    """Manages a per-user Startup folder shortcut (.lnk) on Windows."""

    def __init__(self, startup_dir: Path | None = None) -> None:
        if startup_dir is not None:
            self._dir = startup_dir
        else:
            appdata = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
            self._dir = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"

    @property
    def target_path(self) -> Path:
        return self._dir / "Friday.lnk"

    def is_enabled(self) -> bool:
        return self.target_path.is_file()

    def enable(self) -> Path:
        self._dir.mkdir(parents=True, exist_ok=True)
        cmd_parts = _resolve_friday_command()
        exe = cmd_parts[0].replace("'", "''")
        args = " ".join(cmd_parts[1:]).replace("'", "''")
        lnk = str(self.target_path).replace("'", "''")
        script = (
            f"$ws = New-Object -ComObject WScript.Shell; "
            f"$sc = $ws.CreateShortcut('{lnk}'); "
            f"$sc.TargetPath = '{exe}'; "
            f"$sc.Arguments = '{args}'; "
            f"$sc.WindowStyle = 7; "
            f"$sc.Save()"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            check=True,
            capture_output=True,
            text=True,
        )
        return self.target_path

    def disable(self) -> Path | None:
        shortcut = self.target_path
        if not shortcut.exists():
            return None
        shortcut.unlink()
        return shortcut


def get_autostart_manager() -> AutostartManager:
    """Return the OS-appropriate autostart manager implementation."""
    if sys.platform == "win32":
        return WindowsAutostartManager()
    return MacOSAutostartManager()
