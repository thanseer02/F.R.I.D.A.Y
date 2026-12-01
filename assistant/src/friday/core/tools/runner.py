"""Tool argument validation, permission enforcement, 5s timeout execution, and audit logging."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from friday.core.config import ToolsSection
from friday.core.tools.audit import ToolAuditLog
from friday.core.tools.permissions import evaluate_permission
from friday.core.tools.registry import ToolRegistry
from friday.interfaces.tool import Tool, ToolResult

ConfirmDecision = Literal["allow_once", "always_allow", "deny"]
ConfirmCallback = Callable[[Tool, dict[str, Any], bool], Awaitable[ConfirmDecision]]


def validate_tool_args(tool: Tool, args: dict[str, Any]) -> str | None:
    """Validate ``args`` against ``tool.params_schema``. Returns error message or None."""
    if not isinstance(args, dict):
        return "Arguments must be a JSON object."
    schema = tool.params_schema or {}
    required = schema.get("required") or []
    props = schema.get("properties") or {}
    for req in required:
        if req not in args or args[req] is None or args[req] == "":
            return f"Missing required argument '{req}'."
    for key, val in args.items():
        if props and key not in props:
            return f"Unknown argument '{key}'."
        expected_type = (props.get(key) or {}).get("type")
        if expected_type == "integer" and not isinstance(val, int):
            return f"Argument '{key}' must be an integer."
        if expected_type == "string" and not isinstance(val, str):
            return f"Argument '{key}' must be a string."
        if expected_type == "boolean" and not isinstance(val, bool):
            return f"Argument '{key}' must be a boolean."
    return None


class ToolRunner:
    """Validates, authorizes, executes (5s timeout), and audits tool calls."""

    def __init__(
        self,
        registry: ToolRegistry,
        config: ToolsSection,
        audit_log: ToolAuditLog | None = None,
        *,
        timeout_seconds: float = 5.0,
        on_always_allow: Callable[[str], None] | None = None,
    ) -> None:
        self.registry = registry
        self.config = config
        self.audit_log = audit_log
        self.timeout_seconds = max(0.5, float(timeout_seconds))
        self._on_always_allow = on_always_allow

    def _log(self, tool_name: str, args: dict[str, Any], result: str, approved_by: str) -> None:
        if self.audit_log is not None:
            self.audit_log.record(
                tool=tool_name,
                arguments=args,
                result=result,
                approved_by=approved_by,
            )

    async def execute(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        confirm_cb: ConfirmCallback | None = None,
    ) -> ToolResult:
        tool = self.registry.get(tool_name)
        if tool is None:
            msg = f"Unknown tool '{tool_name}'."
            self._log(tool_name, args if isinstance(args, dict) else {}, msg, "denied:unknown")
            return ToolResult(ok=False, output=msg)

        err = validate_tool_args(tool, args)
        if err is not None:
            self._log(tool.name, args if isinstance(args, dict) else {}, err, "denied:invalid_args")
            return ToolResult(ok=False, output=err)

        perm = evaluate_permission(tool, self.config)
        if perm.action == "deny":
            self._log(tool.name, args, perm.reason, "denied:policy")
            return ToolResult(ok=False, output=perm.reason)

        approved_by = "auto"
        if perm.action == "ask":
            if confirm_cb is None:
                msg = f"Permission required for '{tool.name}', but no confirmation handler is available."
                self._log(tool.name, args, msg, "denied:no_prompt")
                return ToolResult(ok=False, output=msg)

            decision = await confirm_cb(tool, args, perm.can_always_allow)
            if decision == "deny":
                msg = f"Cancelled '{tool.name}'."
                self._log(tool.name, args, msg, "denied:user")
                return ToolResult(ok=False, output=msg)
            if decision == "always_allow" and perm.can_always_allow:
                approved_by = "user:always"
                if tool.name not in self.config.always_allowed_tools:
                    self.config.always_allowed_tools.append(tool.name)
                if self._on_always_allow is not None:
                    self._on_always_allow(tool.name)
            else:
                approved_by = "user:once"

        try:
            result = await asyncio.wait_for(tool.run(args), timeout=self.timeout_seconds)
        except TimeoutError:
            msg = f"Tool '{tool.name}' timed out after {self.timeout_seconds:.0f}s."
            self._log(tool.name, args, msg, approved_by)
            return ToolResult(ok=False, output=msg)
        except Exception as exc:
            msg = f"Tool '{tool.name}' failed: {exc}"
            self._log(tool.name, args, msg, approved_by)
            return ToolResult(ok=False, output=msg)

        self._log(tool.name, args, result.output, approved_by)
        return result
