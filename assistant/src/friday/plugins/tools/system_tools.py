"""Safe local system tools delegating OS calls to friday.platform.tools."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

from friday.core.config import ToolsSection
from friday.core.reminders.models import OneOffSchedule, Reminder
from friday.core.reminders.store import ReminderStore
from friday.core.tools.permissions import PathSecurityError, is_app_allowed, resolve_safe_path
from friday.core.tools.registry import ToolRegistry
from friday.interfaces.tool import RiskLevel, Tool, ToolResult
from friday.platform.tools import (
    clipboard_get_os,
    clipboard_set_os,
    get_system_info_os,
    open_app_os,
    open_path_os,
    screenshot_to_file_os,
    set_mute_os,
    set_volume_os,
)


class OpenAppTool(Tool):
    def __init__(self, config: ToolsSection) -> None:
        self._config = config

    @property
    def name(self) -> str:
        return "open_app"

    @property
    def description(self) -> str:
        return "Open an application from the configured allowlist."

    @property
    def risk_level(self) -> RiskLevel:
        return "write"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        app_name = str(args["name"]).strip()
        if not is_app_allowed(app_name, self._config.allowed_apps):
            return ToolResult(ok=False, output=f"App '{app_name}' is not in allowed_apps.")
        ok, msg = await asyncio.to_thread(open_app_os, app_name)
        return ToolResult(ok=ok, output=msg)


class OpenFolderTool(Tool):
    def __init__(self, config: ToolsSection) -> None:
        self._config = config

    @property
    def name(self) -> str:
        return "open_folder"

    @property
    def description(self) -> str:
        return "Open a folder strictly inside allowed_folders."

    @property
    def risk_level(self) -> RiskLevel:
        return "write"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        try:
            target = resolve_safe_path(str(args["path"]), self._config.allowed_folders)
        except PathSecurityError as exc:
            return ToolResult(ok=False, output=str(exc))
        ok, msg = await asyncio.to_thread(open_path_os, target)
        return ToolResult(ok=ok, output=msg)


class OpenFileTool(Tool):
    def __init__(self, config: ToolsSection) -> None:
        self._config = config

    @property
    def name(self) -> str:
        return "open_file"

    @property
    def description(self) -> str:
        return "Open a file strictly inside allowed_folders."

    @property
    def risk_level(self) -> RiskLevel:
        return "write"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        try:
            target = resolve_safe_path(str(args["path"]), self._config.allowed_folders)
        except PathSecurityError as exc:
            return ToolResult(ok=False, output=str(exc))
        ok, msg = await asyncio.to_thread(open_path_os, target)
        return ToolResult(ok=ok, output=msg)


class SystemInfoTool(Tool):
    @property
    def name(self) -> str:
        return "system_info"

    @property
    def description(self) -> str:
        return "Read local battery, disk space, uptime, and Wi-Fi status."

    @property
    def risk_level(self) -> RiskLevel:
        return "read"

    async def run(self, args: dict[str, Any]) -> ToolResult:
        info = await asyncio.to_thread(get_system_info_os)
        summary = (
            f"Battery: {info['battery']} | Disk: {info['disk']} | "
            f"Uptime: {info['uptime']} | Wi-Fi: {info['wifi']}"
        )
        return ToolResult(ok=True, output=summary, data=info)


class VolumeTool(Tool):
    @property
    def name(self) -> str:
        return "volume"

    @property
    def description(self) -> str:
        return "Set system output volume (0-100)."

    @property
    def risk_level(self) -> RiskLevel:
        return "write"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"level": {"type": "integer"}}, "required": ["level"]}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        ok, msg = await asyncio.to_thread(set_volume_os, int(args["level"]))
        return ToolResult(ok=ok, output=msg)


class MuteTool(Tool):
    @property
    def name(self) -> str:
        return "mute"

    @property
    def description(self) -> str:
        return "Mute or unmute system audio."

    @property
    def risk_level(self) -> RiskLevel:
        return "write"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"muted": {"type": "boolean"}}, "required": ["muted"]}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        ok, msg = await asyncio.to_thread(set_mute_os, bool(args["muted"]))
        return ToolResult(ok=ok, output=msg)


class ClipboardGetTool(Tool):
    @property
    def name(self) -> str:
        return "clipboard_get"

    @property
    def description(self) -> str:
        return "Read plain text from the clipboard (asks every time)."

    @property
    def risk_level(self) -> RiskLevel:
        return "read"

    @property
    def always_ask(self) -> bool:
        return True

    async def run(self, args: dict[str, Any]) -> ToolResult:
        ok, text = await asyncio.to_thread(clipboard_get_os)
        return ToolResult(ok=ok, output=text if text else "(Clipboard is empty)")


class ClipboardSetTool(Tool):
    @property
    def name(self) -> str:
        return "clipboard_set"

    @property
    def description(self) -> str:
        return "Copy text to the clipboard."

    @property
    def risk_level(self) -> RiskLevel:
        return "write"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        ok, msg = await asyncio.to_thread(clipboard_set_os, str(args["text"]))
        return ToolResult(ok=ok, output=msg)


class ScreenshotTool(Tool):
    def __init__(self, config: ToolsSection) -> None:
        self._config = config

    @property
    def name(self) -> str:
        return "screenshot_to_file"

    @property
    def description(self) -> str:
        return "Capture screen into an allowed folder (asks every time)."

    @property
    def risk_level(self) -> RiskLevel:
        return "system"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"path": {"type": "string"}}, "required": []}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        raw = str(args.get("path") or f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png")
        try:
            target = resolve_safe_path(raw, self._config.allowed_folders)
        except PathSecurityError as exc:
            return ToolResult(ok=False, output=str(exc))
        ok, msg = await asyncio.to_thread(screenshot_to_file_os, target)
        return ToolResult(ok=ok, output=msg)


class CreateNoteFileTool(Tool):
    def __init__(self, config: ToolsSection) -> None:
        self._config = config

    @property
    def name(self) -> str:
        return "create_note_file"

    @property
    def description(self) -> str:
        return "Create a note file inside an allowed folder (never overwrites existing files)."

    @property
    def risk_level(self) -> RiskLevel:
        return "write"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"name": {"type": "string"}, "text": {"type": "string"}},
            "required": ["name", "text"],
        }

    async def run(self, args: dict[str, Any]) -> ToolResult:
        try:
            target = resolve_safe_path(str(args["name"]), self._config.allowed_folders)
        except PathSecurityError as exc:
            return ToolResult(ok=False, output=str(exc))
        if target.exists():
            return ToolResult(ok=False, output=f"File '{target.name}' already exists; refusing to overwrite.")
        target.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(target.write_text, str(args["text"]), encoding="utf-8")
        return ToolResult(ok=True, output=f"Created {target}.")


class SetTimerTool(Tool):
    def __init__(self, reminder_store: ReminderStore | None = None) -> None:
        self._reminder_store = reminder_store

    @property
    def name(self) -> str:
        return "set_timer"

    @property
    def description(self) -> str:
        return "Schedule a countdown timer via the reminders scheduler."

    @property
    def risk_level(self) -> RiskLevel:
        return "read"

    @property
    def params_schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"minutes": {"type": "integer"}}, "required": ["minutes"]}

    async def run(self, args: dict[str, Any]) -> ToolResult:
        mins = max(1, int(args["minutes"]))
        if self._reminder_store is not None:
            fire_at = (datetime.now() + timedelta(minutes=mins)).replace(microsecond=0)
            self._reminder_store.add_reminder(
                Reminder(
                    id=None,
                    kind="custom",
                    title=f"{mins}-minute timer",
                    schedule=OneOffSchedule(at=fire_at),
                    enabled=True,
                    category="custom",
                )
            )
        return ToolResult(ok=True, output=f"Timer set for {mins} minute{'s' if mins != 1 else ''}.")


def register_default_tools(
    registry: ToolRegistry,
    *,
    config: ToolsSection,
    reminder_store: ReminderStore | None = None,
) -> None:
    """Register lazy factories for all built-in safe system tools."""
    registry.register_factory("open_app", lambda: OpenAppTool(config))
    registry.register_factory("open_folder", lambda: OpenFolderTool(config))
    registry.register_factory("open_file", lambda: OpenFileTool(config))
    registry.register_factory("system_info", lambda: SystemInfoTool())
    registry.register_factory("volume", lambda: VolumeTool())
    registry.register_factory("mute", lambda: MuteTool())
    registry.register_factory("clipboard_get", lambda: ClipboardGetTool())
    registry.register_factory("clipboard_set", lambda: ClipboardSetTool())
    registry.register_factory("screenshot_to_file", lambda: ScreenshotTool(config))
    registry.register_factory("create_note_file", lambda: CreateNoteFileTool(config))
    registry.register_factory("set_timer", lambda: SetTimerTool(reminder_store))
