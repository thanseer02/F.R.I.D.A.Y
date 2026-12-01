"""Unit & integration tests for PHASE TOOLS: permissions, path traversal, audit, timeouts, intent, and UI."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig, ToolsSection
from friday.core.tools.audit import ToolAuditLog
from friday.core.tools.intent import parse_llm_tool_call, parse_tool_intent
from friday.core.tools.permissions import PathSecurityError, evaluate_permission, is_app_allowed, resolve_safe_path
from friday.core.tools.registry import ToolRegistry
from friday.core.tools.runner import ToolRunner
from friday.desktop.permission_card import PermissionCard
from friday.desktop.theme import DARK_PALETTE
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.tool import RiskLevel, Tool, ToolResult
from friday.plugins.tools.system_tools import register_default_tools


class _SlowTool(Tool):
    @property
    def name(self) -> str:
        return "slow_tool"

    @property
    def description(self) -> str:
        return "Sleeps past timeout."

    @property
    def risk_level(self) -> RiskLevel:
        return "read"

    async def run(self, args: dict) -> ToolResult:
        await asyncio.sleep(2.0)
        return ToolResult(ok=True, output="done")


class _FakeBackend(LLMBackend):
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.idx = 0

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        out = self.responses[min(self.idx, len(self.responses) - 1)]
        self.idx += 1
        yield out

    async def unload(self) -> None:
        return None


def test_path_traversal_and_allowlists(tmp_path: Path) -> None:
    allowed = tmp_path / "Friday"
    allowed.mkdir()
    outside = tmp_path / "Secret"
    outside.mkdir()
    (outside / "secret.txt").write_text("nope", encoding="utf-8")

    # Valid relative & absolute inside allowed
    assert resolve_safe_path("note.txt", [str(allowed)]) == (allowed / "note.txt").resolve()
    assert resolve_safe_path(str(allowed), [str(allowed)]) == allowed.resolve()

    # Traversal attempts
    for bad in [
        "../Secret/secret.txt",
        "../../etc/passwd",
        str(outside / "secret.txt"),
        "\\\\server\\share\\file.txt",
        "//server/share/file.txt",
        "C:\\Windows\\System32\\cmd.exe",
    ]:
        with pytest.raises(PathSecurityError):
            resolve_safe_path(bad, [str(allowed)])

    # Symlink escaping allowed folder
    link_path = allowed / "escape_link"
    link_path.symlink_to(outside)
    with pytest.raises(PathSecurityError):
        resolve_safe_path(str(link_path / "secret.txt"), [str(allowed)])

    # App allowlist
    assert is_app_allowed("Safari", ["Safari", "Notes"])
    assert is_app_allowed("safari", ["Safari"])
    assert not is_app_allowed("Terminal", ["Safari", "Notes"])


def test_permission_matrix_defaults() -> None:
    reg = ToolRegistry()
    cfg = ToolsSection()  # defaults: only system_info and set_timer enabled
    register_default_tools(reg, config=cfg)

    assert evaluate_permission(reg.get("system_info"), cfg).action == "allow"
    assert evaluate_permission(reg.get("clipboard_get"), cfg).action == "ask"
    assert evaluate_permission(reg.get("clipboard_get"), cfg).can_always_allow is False
    # Write/system tools are OFF by default
    assert evaluate_permission(reg.get("volume"), cfg).action == "deny"
    assert evaluate_permission(reg.get("screenshot_to_file"), cfg).action == "deny"

    cfg_on = ToolsSection(enabled_tools=["system_info", "volume", "screenshot_to_file"])
    p_vol = evaluate_permission(reg.get("volume"), cfg_on)
    assert p_vol.action == "ask" and p_vol.can_always_allow is True
    p_shot = evaluate_permission(reg.get("screenshot_to_file"), cfg_on)
    assert p_shot.action == "ask" and p_shot.can_always_allow is False


@pytest.mark.asyncio
async def test_runner_validation_timeout_and_audit_log(tmp_path: Path) -> None:
    audit = ToolAuditLog(tmp_path / "audit.db")
    reg = ToolRegistry()
    cfg = ToolsSection(enabled_tools=["system_info", "volume", "slow_tool"])
    register_default_tools(reg, config=cfg)
    reg.register(_SlowTool())
    runner = ToolRunner(reg, cfg, audit, timeout_seconds=0.5)

    try:
        # Unknown tool
        r_unk = await runner.execute("rm_rf", {})
        assert not r_unk.ok

        # Malformed args
        r_bad = await runner.execute("volume", {"level": "loud"})
        assert not r_bad.ok

        # Timeout
        r_to = await runner.execute("slow_tool", {})
        assert not r_to.ok and "timed out" in r_to.output.lower()

        entries = audit.list_recent(limit=10)
        assert len(entries) == 3
        assert {e.tool for e in entries} == {"rm_rf", "volume", "slow_tool"}
    finally:
        audit.close()


@pytest.mark.parametrize(
    "phrase,expected_tool",
    [
        ("open Safari", "open_app"),
        ("launch Notes", "open_app"),
        ("open folder ~/Documents/Friday", "open_folder"),
        ("open file todo.txt", "open_file"),
        ("what's my battery", "system_info"),
        ("battery level", "system_info"),
        ("disk space", "system_info"),
        ("uptime", "system_info"),
        ("wifi status", "system_info"),
        ("system info", "system_info"),
        ("set volume to 30", "volume"),
        ("volume 80", "volume"),
        ("mute", "mute"),
        ("unmute", "mute"),
        ("get clipboard", "clipboard_get"),
        ("what's on my clipboard", "clipboard_get"),
        ("copy hello world", "clipboard_set"),
        ("set clipboard to abc", "clipboard_set"),
        ("take a screenshot", "screenshot_to_file"),
        ("screenshot", "screenshot_to_file"),
        ("create note file todo.txt with buy milk", "create_note_file"),
        ("timer for 10 minutes", "set_timer"),
        ("set a timer for 5 mins", "set_timer"),
        ("open app Calculator", "open_app"),
        ("storage", "system_info"),
    ],
)
def test_intent_matching_25_phrases(phrase: str, expected_tool: str) -> None:
    intent = parse_tool_intent(phrase)
    assert intent is not None, f"Expected tool for {phrase}"
    assert intent.tool_name == expected_tool


@pytest.mark.parametrize(
    "chat_text",
    [
        "what is Safari?",
        "how does a battery work?",
        "explain disk space allocation",
        "tell me about volume control",
        "hi Friday",
    ],
)
def test_normal_chat_does_not_trigger_tools(chat_text: str) -> None:
    assert parse_tool_intent(chat_text) is None


@pytest.mark.asyncio
async def test_open_folder_permission_approve_and_deny_with_fake_backend(tmp_path: Path, monkeypatch) -> None:
    allowed = tmp_path / "Friday"
    allowed.mkdir()
    monkeypatch.setattr("friday.plugins.tools.system_tools.open_path_os", lambda p: (True, f"Opened {p}"))

    cfg = AssistantConfig(
        tools=ToolsSection(
            enabled=True,
            allowed_folders=[str(allowed)],
            enabled_tools=["open_folder"],
            require_confirmation=True,
        )
    )
    audit = ToolAuditLog(tmp_path / "audit.db")
    reg = ToolRegistry()
    register_default_tools(reg, config=cfg.tools)
    runner = ToolRunner(reg, cfg.tools, audit)
    backend = _FakeBackend(["unused"])

    try:
        # 1. Deny
        async def _deny(tool, args, can_always):
            return "deny"

        eng_deny = ChatEngine(backend, config=cfg, tool_runner=runner, tool_confirm_cb=_deny)
        evs_deny = [ev async for ev in eng_deny.send_message(f"open folder {allowed}")]
        assert "Cancelled" in evs_deny[-1].data.get("reply", "")

        # 2. Approve once
        async def _allow(tool, args, can_always):
            return "allow_once"

        eng_allow = ChatEngine(backend, config=cfg, tool_runner=runner, tool_confirm_cb=_allow)
        evs_allow = [ev async for ev in eng_allow.send_message(f"open folder {allowed}")]
        assert "Opened" in evs_allow[-1].data.get("reply", "")

        # 3. LLM strict JSON retry
        retry_backend = _FakeBackend(["not json", '{"tool": "system_info", "args": {}}'])
        llm_intent = await parse_llm_tool_call(retry_backend, "check system", reg.ollama_tool_schemas())
        assert llm_intent is not None and llm_intent.tool_name == "system_info"
    finally:
        audit.close()


def test_permission_card_offscreen_smoke() -> None:
    QApplication.instance() or QApplication([])
    card = PermissionCard(DARK_PALETTE)
    decisions: list[str] = []
    card.decision_made.connect(decisions.append)
    card.prompt("open_folder", '{"path": "~/Documents/Friday"}', True)
    assert not card.isHidden()
    card._allow_once_btn.click()
    assert card.isHidden()
    assert decisions == ["allow_once"]
