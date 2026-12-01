"""Cross-platform process/meeting/browser facade isolating sys.platform inside platform/."""

from __future__ import annotations

import sys


def list_running_apps() -> list[str]:
    if sys.platform == "darwin":
        from friday.platform.macos.process_info import list_running_apps as _fn

        return _fn()
    if sys.platform == "win32":
        from friday.platform.windows.process_info import list_running_apps as _fn

        return _fn()
    return []


def foreground_app() -> str:
    if sys.platform == "darwin":
        from friday.platform.macos.process_info import foreground_app as _fn

        return _fn()
    if sys.platform == "win32":
        from friday.platform.windows.process_info import foreground_app as _fn

        return _fn()
    return ""


def is_os_dnd_enabled() -> bool:
    if sys.platform == "darwin":
        from friday.platform.macos.process_info import is_macos_dnd_enabled

        return is_macos_dnd_enabled()
    return False


def open_browser_tab_urls() -> set[str]:
    if sys.platform == "darwin":
        from friday.platform.macos.process_info import open_browser_tab_urls as _fn

        return _fn()
    return set()


def open_url_os(url: str) -> bool:
    if sys.platform == "darwin":
        from friday.platform.macos.process_info import open_url_os as _fn

        return _fn(url)
    if sys.platform == "win32":
        from friday.platform.windows.process_info import open_url_os as _fn

        return _fn(url)
    return False
