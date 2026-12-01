"""Strict path-traversal guards, allowlists, and risk-level permission matrix."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Literal

from friday.core.config import ToolsSection
from friday.interfaces.tool import Tool

PermissionAction = Literal["allow", "ask", "deny"]

_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")


@dataclass(frozen=True, slots=True)
class PermissionCheck:
    """Outcome of evaluating whether a tool invocation is allowed, asks, or denied."""

    action: PermissionAction
    reason: str = ""
    can_always_allow: bool = False


class PathSecurityError(ValueError):
    """Raised when a path escapes the configured allowed folders or uses traversal."""


def resolve_safe_path(
    raw_path: str,
    allowed_folders: Sequence[str],
    *,
    default_to_first_allowed: bool = False,
) -> Path:
    """Resolve ``raw_path`` strictly inside ``allowed_folders``, rejecting traversal & symlinks outside."""
    cleaned = raw_path.strip()
    if not cleaned:
        if default_to_first_allowed and allowed_folders:
            cleaned = allowed_folders[0]
        else:
            raise PathSecurityError("Path must not be empty.")

    # Reject explicit UNC paths and '..' traversal segments upfront
    if cleaned.startswith(("\\\\", "//")):
        raise PathSecurityError("UNC network paths are not allowed.")
    parts = re.split(r"[\\/]+", cleaned)
    if ".." in parts:
        raise PathSecurityError("Path traversal ('..') is not allowed.")

    roots = [Path(os.path.expanduser(f)).resolve() for f in allowed_folders if f.strip()]
    if not roots:
        raise PathSecurityError("No allowed folders are configured.")

    # Relative path (not starting with ~, /, or C:\) resolves relative to the first allowed folder
    is_win_abs = bool(_WIN_DRIVE_RE.match(cleaned))
    if not cleaned.startswith(("~", "/")) and not is_win_abs:
        candidate = (roots[0] / cleaned).resolve()
    else:
        if is_win_abs and os.name != "nt":
            raise PathSecurityError("Windows drive paths are outside allowed folders.")
        candidate = Path(os.path.expanduser(cleaned)).resolve()

    for root in roots:
        try:
            if candidate == root or candidate.is_relative_to(root):
                return candidate
        except ValueError:
            continue

    raise PathSecurityError(f"Path '{cleaned}' is outside allowed folders.")


def is_app_allowed(app_name: str, allowed_apps: Sequence[str]) -> bool:
    """Return True iff ``app_name`` matches an entry in ``allowed_apps`` (case-insensitive)."""
    target = " ".join(app_name.strip().lower().split())
    if not target:
        return False
    return any(" ".join(a.strip().lower().split()) == target for a in allowed_apps if a.strip())


def evaluate_permission(
    tool: Tool,
    config: ToolsSection,
) -> PermissionCheck:
    """Evaluate read/write/system risk matrix against user config & allowlists."""
    if not config.enabled:
        return PermissionCheck(action="deny", reason="Tools are disabled in config.")

    # Write and system tools are OFF by default unless explicitly enabled in config.enabled_tools
    if tool.risk_level in {"write", "system"} and tool.name not in config.enabled_tools:
        return PermissionCheck(
            action="deny",
            reason=f"Tool '{tool.name}' is disabled. Enable it in Settings -> Tools.",
        )

    if tool.always_ask or tool.risk_level == "system":
        return PermissionCheck(
            action="ask",
            reason=f"'{tool.name}' requires confirmation every time.",
            can_always_allow=False,
        )

    if tool.risk_level == "read":
        return PermissionCheck(action="allow", can_always_allow=False)

    # tool.risk_level == "write"
    if tool.name in config.always_allowed_tools or not config.require_confirmation:
        return PermissionCheck(action="allow", can_always_allow=True)

    return PermissionCheck(
        action="ask",
        reason=f"'{tool.name}' modifies system state or files.",
        can_always_allow=True,
    )
