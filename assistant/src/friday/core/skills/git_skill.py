"""Read-only Git inspector skill ('git status', 'what's uncommitted') with 3s timeouts."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import subprocess
from typing import Any

from friday.core.config import GitSection
from friday.core.skills.registry import Skill
from friday.interfaces.tool import RiskLevel, ToolResult


def inspect_git_repo(repo_path: Path, *, timeout: float = 3.0) -> dict[str, Any]:
    """Inspect branch, uncommitted file count, and unpushed commit count (read-only)."""
    target = str(repo_path)
    if not repo_path.is_dir():
        return {"repo": repo_path.name, "error": "Directory not found"}

    def _git(*git_args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", target, *git_args],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    branch_res = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch_res.returncode != 0:
        return {"repo": repo_path.name, "error": "Not a git repository"}
    branch = branch_res.stdout.strip()

    status_res = _git("status", "--porcelain")
    dirty_lines = [ln for ln in status_res.stdout.splitlines() if ln.strip()]

    unpushed = 0
    ahead_res = _git("rev-list", "--count", "@{u}..HEAD")
    if ahead_res.returncode == 0 and ahead_res.stdout.strip().isdigit():
        unpushed = int(ahead_res.stdout.strip())

    return {
        "repo": repo_path.name,
        "branch": branch,
        "uncommitted": len(dirty_lines),
        "unpushed": unpushed,
    }


class GitSkill(Skill):
    """Read-only git status & unpushed commit inspector for configured repositories."""

    def __init__(self, git_config: GitSection | None = None) -> None:
        self._cfg = git_config or GitSection()

    @property
    def name(self) -> str:
        return "git"

    @property
    def triggers(self) -> tuple[str, ...]:
        return ("git status", "what's uncommitted", "whats uncommitted", "uncommitted changes")

    @property
    def risk_level(self) -> RiskLevel:
        return "read"

    async def run(self, args: dict[str, Any]) -> ToolResult:
        repos = [Path(os.path.expanduser(r)).resolve() for r in self._cfg.repositories if r.strip()]
        if not repos:
            return ToolResult(ok=False, output="No repositories configured under [git].")

        results = await asyncio.gather(
            *(asyncio.to_thread(inspect_git_repo, r) for r in repos),
            return_exceptions=True,
        )
        lines: list[str] = ["Git status:"]
        for item in results:
            if isinstance(item, Exception):
                lines.append(f"- Error: {item}")
            elif "error" in item:
                lines.append(f"- {item['repo']}: {item['error']}")
            else:
                lines.append(
                    f"- {item['repo']} ({item['branch']}): "
                    f"{item['uncommitted']} uncommitted, {item['unpushed']} unpushed"
                )
        return ToolResult(ok=True, output="\n".join(lines))
