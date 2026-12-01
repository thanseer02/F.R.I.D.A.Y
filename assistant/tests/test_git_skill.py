from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from friday.core.config import GitSection
from friday.core.skills.git_skill import GitSkill, inspect_git_repo


@pytest.mark.asyncio
async def test_git_skill_inspects_real_repo_read_only(tmp_path: Path) -> None:
    repo = tmp_path / "demo_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True, capture_output=True)

    readme = repo / "README.md"
    readme.write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    # Make working tree dirty
    (repo / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")

    summary = inspect_git_repo(repo)
    assert summary["repo"] == "demo_repo"
    assert summary["uncommitted"] == 1

    skill = GitSkill(git_config=GitSection(repositories=[str(repo)]))
    args = skill.matches("what's uncommitted")
    assert args is not None
    result = await skill.run(args)
    assert result.ok is True
    assert "demo_repo" in result.output
