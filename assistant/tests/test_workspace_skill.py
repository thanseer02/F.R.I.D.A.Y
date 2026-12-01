from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from friday.core.config import WorkspaceSection
from friday.core.skills.workspace_skill import WorkspaceSkill


@pytest.mark.asyncio
async def test_workspace_skill_skips_running_apps_and_open_tabs() -> None:
    mock_open_app = MagicMock(return_value=(True, "opened"))
    mock_open_url = MagicMock(return_value=True)
    skill = WorkspaceSkill(
        workspace_config=WorkspaceSection(
            apps=["Visual Studio Code", "Slack"],
            urls=["https://github.com", "https://calendar.google.com"],
        ),
        running_apps_fn=lambda: ["Slack"],
        open_tabs_fn=lambda: {"https://github.com"},
        open_app_fn=mock_open_app,
        open_url_fn=mock_open_url,
    )
    args = skill.matches("start my workday")
    assert args is not None

    result = await skill.run(args)

    mock_open_app.assert_called_once_with("Visual Studio Code")
    mock_open_url.assert_called_once_with("https://calendar.google.com")
    assert result.ok is True
    assert "Visual Studio Code" in result.output
    assert "https://calendar.google.com" in result.output
