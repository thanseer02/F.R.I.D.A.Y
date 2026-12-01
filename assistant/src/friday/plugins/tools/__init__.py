"""Built-in safe macOS/Windows system tool plugins."""

from friday.plugins.tools.system_tools import (
    ClipboardGetTool,
    ClipboardSetTool,
    CreateNoteFileTool,
    MuteTool,
    OpenAppTool,
    OpenFileTool,
    OpenFolderTool,
    ScreenshotTool,
    SetTimerTool,
    SystemInfoTool,
    VolumeTool,
    register_default_tools,
)

__all__ = [
    "ClipboardGetTool",
    "ClipboardSetTool",
    "CreateNoteFileTool",
    "MuteTool",
    "OpenAppTool",
    "OpenFileTool",
    "OpenFolderTool",
    "ScreenshotTool",
    "SetTimerTool",
    "SystemInfoTool",
    "VolumeTool",
    "register_default_tools",
]
