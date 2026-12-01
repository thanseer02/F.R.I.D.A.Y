"""Unit tests for rule-based address command parsing and ChatEngine config persistence."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from pathlib import Path
import pytest

from friday.core.address import AddressBook, execute_address_command, parse_address_command
from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig, load_config
from friday.interfaces.llm import ChatMessage, LLMBackend


@pytest.mark.parametrize(
    ("phrase", "action", "names"),
    [
        ("call me boss", "add", ("boss",)),
        ("from now on call me chief", "add", ("chief",)),
        ("Call me tans and sir", "add", ("tans", "sir")),
        ("stop calling me sir", "remove", ("sir",)),
        ("Don't call me boss", "remove", ("boss",)),
    ],
)
def test_parse_address_commands(phrase: str, action: str, names: tuple[str, ...]) -> None:
    cmd = parse_address_command(phrase)
    assert cmd is not None
    assert cmd.action == action
    assert cmd.names == names


@pytest.mark.parametrize(
    "non_command",
    [
        "call me later about the report",
        "can you call me tomorrow",
        "please stop calling me every 5 minutes",
        "what do you call me?",
        "explain Python generators",
    ],
)
def test_normal_sentences_are_not_address_commands(non_command: str) -> None:
    assert parse_address_command(non_command) is None


class _ExplodingBackend(LLMBackend):
    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        raise AssertionError("LLM must not be called for address commands")
        yield ""  # pragma: no cover

    async def unload(self) -> None:
        return None


@pytest.mark.asyncio
async def test_chat_engine_address_command_persists_without_llm(tmp_path: Path) -> None:
    user_cfg = tmp_path / "config.toml"
    cfg = AssistantConfig()
    ab = AddressBook(["boss", "sir", "tans"], mode="round_robin", frequency="often")
    engine = ChatEngine(
        backend=_ExplodingBackend(),
        config=cfg,
        address_book=ab,
        user_config_path=user_cfg,
    )

    ev_add = [ev async for ev in engine.send_message("from now on call me chief", web_search=False)]
    done_add = [e for e in ev_add if e.type == "done"][0]
    assert "chief" in done_add.data["reply"]
    assert "chief" in ab.names

    ev_rem = [ev async for ev in engine.send_message("stop calling me boss", web_search=False)]
    done_rem = [e for e in ev_rem if e.type == "done"][0]
    assert "'boss'" in done_rem.data["reply"]
    assert "boss" not in [n.lower() for n in ab.names]

    reloaded = load_config(user_config_path=user_cfg)
    assert reloaded.persona.address_names == ["sir", "tans", "chief"]

    # Direct execute helper test as well
    out = execute_address_command(
        parse_address_command("call me ace"),  # type: ignore[arg-type]
        ab,
        cfg.persona,
    )
    assert "ace" in out
