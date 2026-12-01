"""Rule-based tool intent matching and optional strict-JSON LLM tool calling."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

from friday.interfaces.llm import ChatMessage, LLMBackend


@dataclass(frozen=True, slots=True)
class ToolIntent:
    """Parsed tool name and arguments."""

    tool_name: str
    args: dict[str, Any]


_OPEN_FOLDER_RE = re.compile(
    r"^(?:please\s+)?open\s+(?:the\s+)?folder\s+(.+?)[?.!]*$",
    re.IGNORECASE,
)
_OPEN_FILE_RE = re.compile(
    r"^(?:please\s+)?open\s+(?:the\s+)?file\s+(.+?)[?.!]*$",
    re.IGNORECASE,
)
_OPEN_APP_RE = re.compile(
    r"^(?:please\s+)?(?:open|launch|start)\s+(?:app\s+)?([A-Za-z0-9 ._+-]{2,40})[?.!]*$",
    re.IGNORECASE,
)
_SYS_INFO_RE = re.compile(
    r"^(?:(?:what(?:'s|\s+is)\s+(?:my\s+)?)?(?:battery(?:\s+level)?|disk\s+space|storage|uptime|wi-?fi(?:\s+status)?|system\s+info(?:rmation)?))[?.!]*$",
    re.IGNORECASE,
)
_VOLUME_RE = re.compile(
    r"^(?:please\s+)?(?:set\s+(?:the\s+)?)?volume\s+(?:to\s+)?(\d{1,3})%?[?.!]*$",
    re.IGNORECASE,
)
_MUTE_RE = re.compile(r"^(?:please\s+)?mute(?:\s+(?:audio|sound|volume))?[?.!]*$", re.IGNORECASE)
_UNMUTE_RE = re.compile(r"^(?:please\s+)?unmute(?:\s+(?:audio|sound|volume))?[?.!]*$", re.IGNORECASE)
_CLIP_GET_RE = re.compile(
    r"^(?:please\s+)?(?:get\s+clipboard|read\s+clipboard|what(?:'s|\s+is)\s+(?:in|on)\s+(?:my\s+)?clipboard)[?.!]*$",
    re.IGNORECASE,
)
_CLIP_SET_RE = re.compile(
    r"^(?:please\s+)?(?:copy|set\s+clipboard(?:\s+to)?)\s+(.+)$",
    re.IGNORECASE,
)
_SCREENSHOT_RE = re.compile(
    r"^(?:please\s+)?(?:take\s+(?:a\s+)?screenshot|screenshot)(?:\s+(?:to|as)\s+(.+?))?[?.!]*$",
    re.IGNORECASE,
)
_CREATE_NOTE_FILE_RE = re.compile(
    r"^(?:please\s+)?create\s+note\s+file\s+(\S+)\s+(?:with|containing)\s+(.+)$",
    re.IGNORECASE,
)
_TIMER_RE = re.compile(
    r"^(?:please\s+)?(?:set\s+(?:a\s+)?)?timer\s+(?:for\s+)?(\d+)\s*(?:minutes?|mins?|m)[?.!]*$",
    re.IGNORECASE,
)


def parse_tool_intent(text: str) -> ToolIntent | None:
    """Match explicit rule-based system tool commands with zero LLM calls."""
    stripped = text.strip()
    if not stripped:
        return None
    low = stripped.lower()
    if low.startswith(("what is ", "what does ", "how does ", "how do ", "why ", "explain ", "tell me ")):
        if not _SYS_INFO_RE.match(stripped) and not _CLIP_GET_RE.match(stripped):
            return None

    if _SYS_INFO_RE.match(stripped):
        return ToolIntent("system_info", {})

    m_vol = _VOLUME_RE.match(stripped)
    if m_vol:
        return ToolIntent("volume", {"level": max(0, min(100, int(m_vol.group(1))))})

    if _MUTE_RE.match(stripped):
        return ToolIntent("mute", {"muted": True})
    if _UNMUTE_RE.match(stripped):
        return ToolIntent("mute", {"muted": False})

    if _CLIP_GET_RE.match(stripped):
        return ToolIntent("clipboard_get", {})

    m_cset = _CLIP_SET_RE.match(stripped)
    if m_cset:
        return ToolIntent("clipboard_set", {"text": m_cset.group(1).strip()})

    m_shot = _SCREENSHOT_RE.match(stripped)
    if m_shot:
        path = (m_shot.group(1) or "").strip()
        return ToolIntent("screenshot_to_file", {"path": path} if path else {})

    m_cnf = _CREATE_NOTE_FILE_RE.match(stripped)
    if m_cnf:
        return ToolIntent(
            "create_note_file",
            {"name": m_cnf.group(1).strip(), "text": m_cnf.group(2).strip()},
        )

    m_tmr = _TIMER_RE.match(stripped)
    if m_tmr:
        return ToolIntent("set_timer", {"minutes": max(1, int(m_tmr.group(1)))})

    m_fld = _OPEN_FOLDER_RE.match(stripped)
    if m_fld:
        return ToolIntent("open_folder", {"path": m_fld.group(1).strip()})

    m_fil = _OPEN_FILE_RE.match(stripped)
    if m_fil:
        return ToolIntent("open_file", {"path": m_fil.group(1).strip()})

    m_app = _OPEN_APP_RE.match(stripped)
    if m_app:
        return ToolIntent("open_app", {"name": m_app.group(1).strip()})

    return None


async def parse_llm_tool_call(
    backend: LLMBackend,
    user_text: str,
    tool_schemas: list[dict[str, Any]],
) -> ToolIntent | None:
    """Optional strict-JSON tool-call extraction (1 retry on malformed JSON)."""
    tool_names = {s["function"]["name"] for s in tool_schemas if "function" in s}
    sys_prompt = (
        "If the user requests one of these tools, respond ONLY with JSON "
        '{"tool": "<name>", "args": {...}}. Otherwise respond with {"tool": null}. '
        f"Available tools: {sorted(tool_names)}"
    )
    messages = [
        ChatMessage(role="system", content=sys_prompt),
        ChatMessage(role="user", content=user_text),
    ]
    for attempt in range(2):
        chunks: list[str] = []
        async for ch in backend.chat(messages, stream=False, temperature=0.0, num_predict=120):
            chunks.append(ch)
        raw = "".join(chunks).strip()
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("Expected JSON object")
            tname = parsed.get("tool")
            if tname is None:
                return None
            if isinstance(tname, str) and tname in tool_names:
                args = parsed.get("args") or {}
                if isinstance(args, dict):
                    return ToolIntent(tname, args)
            raise ValueError("Invalid tool name or args")
        except Exception:
            if attempt == 0:
                messages.append(ChatMessage(role="assistant", content=raw))
                messages.append(
                    ChatMessage(role="user", content='Invalid JSON. Reply ONLY with {"tool": "<name>"|null, "args": {...}}.')
                )
                continue
            return None
    return None
