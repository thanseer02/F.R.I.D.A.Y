"""Workspace launcher skill ('start my workday') with running-app & open-tab checks."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from friday.core.config import WorkspaceSection
from friday.core.skills.registry import Skill
from friday.interfaces.tool import RiskLevel, ToolResult
from friday.platform.process_info import list_running_apps, open_browser_tab_urls, open_url_os
from friday.platform.tools import open_app_os


class WorkspaceSkill(Skill):
    """Launches configured workday apps and URLs, skipping already-running/open ones."""

    def __init__(
        self,
        workspace_config: WorkspaceSection | None = None,
        *,
        running_apps_fn: Callable[[], list[str]] | None = None,
        open_tabs_fn: Callable[[], set[str]] | None = None,
        open_app_fn: Callable[[str], tuple[bool, str]] | None = None,
        open_url_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self._cfg = workspace_config or WorkspaceSection()
        self._running_apps = running_apps_fn or list_running_apps
        self._open_tabs = open_tabs_fn or open_browser_tab_urls
        self._open_app = open_app_fn or open_app_os
        self._open_url = open_url_fn or open_url_os

    @property
    def name(self) -> str:
        return "workspace"

    @property
    def triggers(self) -> tuple[str, ...]:
        return ("start my workday", "launch workspace", "open workspace")

    @property
    def risk_level(self) -> RiskLevel:
        return "write"

    async def run(self, args: dict[str, Any]) -> ToolResult:
        apps = [a.strip() for a in self._cfg.apps if a.strip()]
        urls = [u.strip() for u in self._cfg.urls if u.strip()]
        if not apps and not urls:
            return ToolResult(
                ok=False,
                output="No apps or URLs configured under [workspace] in config.toml.",
            )

        def _launch() -> list[str]:
            summary: list[str] = []
            running = {r.lower() for r in self._running_apps()}
            for app in apps:
                if app.lower() in running or f"{app.lower()}.exe" in running:
                    summary.append(f"Skipped {app} (already running)")
                    continue
                ok, _ = self._open_app(app)
                summary.append(f"Opened {app}" if ok else f"Failed {app}")

            open_tabs = self._open_tabs()
            for url in urls:
                norm = url.rstrip("/").lower()
                if norm in open_tabs:
                    summary.append(f"Skipped {url} (tab already open)")
                    continue
                ok = self._open_url(url)
                summary.append(f"Opened {url}" if ok else f"Failed {url}")
            return summary

        lines = await asyncio.to_thread(_launch)
        return ToolResult(ok=True, output="\n".join(lines))
