"""Autostart interface and OS stubs (macOS / Windows)."""

from __future__ import annotations

from abc import ABC, abstractmethod
import sys


class AutostartManager(ABC):
    """Abstract interface for registering the assistant to start on login."""

    @abstractmethod
    def is_enabled(self) -> bool:
        """Return True if login autostart is currently enabled."""
        ...

    @abstractmethod
    def enable(self) -> None:
        """Enable login autostart (stub in Phase 0)."""
        ...

    @abstractmethod
    def disable(self) -> None:
        """Disable login autostart (stub in Phase 0)."""
        ...


class MacOSAutostartStub(AutostartManager):
    """Phase 0 stub for macOS LaunchAgent autostart."""

    def is_enabled(self) -> bool:
        return False

    def enable(self) -> None:
        raise NotImplementedError("macOS LaunchAgent autostart is not implemented in Phase 0.")

    def disable(self) -> None:
        raise NotImplementedError("macOS LaunchAgent autostart is not implemented in Phase 0.")


class WindowsAutostartStub(AutostartManager):
    """Phase 0 stub for Windows Task Scheduler / Startup autostart."""

    def is_enabled(self) -> bool:
        return False

    def enable(self) -> None:
        raise NotImplementedError("Windows autostart is not implemented in Phase 0.")

    def disable(self) -> None:
        raise NotImplementedError("Windows autostart is not implemented in Phase 0.")


def get_autostart_manager() -> AutostartManager:
    """Return the OS-appropriate autostart manager implementation."""
    if sys.platform == "darwin":
        return MacOSAutostartStub()
    if sys.platform == "win32":
        return WindowsAutostartStub()
    return MacOSAutostartStub()
