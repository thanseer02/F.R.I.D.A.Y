"""OS-specific adapters isolated from core application logic."""

from __future__ import annotations

from assistant.platform.autostart import AutostartManager, get_autostart_manager
from assistant.platform.metrics import get_process_rss_mb
from assistant.platform.paths import AppPaths, get_app_paths

__all__ = [
    "AppPaths",
    "AutostartManager",
    "get_app_paths",
    "get_autostart_manager",
    "get_process_rss_mb",
]
