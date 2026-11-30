"""OS-specific adapters isolated from core application logic."""

from __future__ import annotations

from friday.platform.autostart import AutostartManager, get_autostart_manager
from friday.platform.metrics import get_process_rss_mb
from friday.platform.paths import AppPaths, get_app_paths, migrate_legacy_app_data

__all__ = [
    "AppPaths",
    "AutostartManager",
    "get_app_paths",
    "get_autostart_manager",
    "get_process_rss_mb",
    "migrate_legacy_app_data",
]
