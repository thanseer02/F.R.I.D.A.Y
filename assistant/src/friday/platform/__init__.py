"""OS-specific adapters isolated from core application logic."""

from __future__ import annotations

from friday.platform.autostart import (
    AutostartManager,
    get_autostart_manager,
    get_os_user_first_name,
)
from friday.platform.desktop import (
    configure_os_app_behavior,
    get_character_window_flags,
    get_panel_window_flags,
    install_qt_signal_wakeup,
    is_os_reduce_motion_enabled,
    stop_process_by_pid,
)
from friday.platform.metrics import get_process_rss_mb
from friday.platform.paths import AppPaths, get_app_paths, migrate_legacy_app_data

__all__ = [
    "AppPaths",
    "AutostartManager",
    "configure_os_app_behavior",
    "get_app_paths",
    "get_autostart_manager",
    "get_character_window_flags",
    "get_os_user_first_name",
    "get_panel_window_flags",
    "get_process_rss_mb",
    "install_qt_signal_wakeup",
    "is_os_reduce_motion_enabled",
    "migrate_legacy_app_data",
    "stop_process_by_pid",
]
