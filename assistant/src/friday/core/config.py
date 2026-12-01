"""TOML configuration loading, user override merging, and Pydantic validation."""

from __future__ import annotations

import json
from pathlib import Path
import tomllib
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from friday.platform.paths import get_app_paths

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "default.toml"
VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


class AppSection(BaseModel):
    """Top-level application settings."""

    name: str = "friday"
    log_level: str = "INFO"
    structured_logs: bool = False

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        upper = value.upper()
        if upper not in VALID_LOG_LEVELS:
            raise ValueError(f"log_level must be one of {sorted(VALID_LOG_LEVELS)}, got '{value}'")
        return upper


class PersonaSection(BaseModel):
    """Assistant persona and user addressing settings."""

    name: str = "Friday"
    address_names: list[str] = Field(default_factory=lambda: ["boss", "sir", "tans"])
    address_mode: str = "random_no_repeat"
    address_frequency: str = "often"
    user_name: str = ""

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("persona.name must be non-empty.")
        return cleaned

    @field_validator("address_mode")
    @classmethod
    def validate_address_mode(cls, value: str) -> str:
        lower = value.strip().lower()
        if lower not in {"round_robin", "random_no_repeat"}:
            raise ValueError("persona.address_mode must be 'round_robin' or 'random_no_repeat'.")
        return lower

    @field_validator("address_frequency")
    @classmethod
    def validate_address_frequency(cls, value: str) -> str:
        lower = value.strip().lower()
        if lower not in {"always", "often", "rarely", "never"}:
            raise ValueError("persona.address_frequency must be always, often, rarely, or never.")
        return lower

    def resolved_address_names(self) -> list[str]:
        """Return configured address_names, including non-empty legacy user_name."""
        from friday.core.address import normalize_names

        combined = list(self.address_names)
        if self.user_name.strip():
            combined.append(self.user_name.strip())
        return normalize_names(combined)


class GreetingsSection(BaseModel):
    """Startup/quit greeting and suggestion chip settings."""

    enabled: bool = True
    on_start: bool = True
    on_quit: bool = True
    bubble_seconds: int = Field(default=6, ge=1, le=30)
    returning_after_days: int = Field(default=3, ge=1)
    suggestions: list[str] = Field(
        default_factory=lambda: [
            "Latest news",
            "Tell me a fun fact",
            "Help me write something",
            "Search the web",
        ]
    )


class SmalltalkSection(BaseModel):
    """Instant local small-talk handling settings."""

    enabled: bool = True


class LLMSection(BaseModel):
    """Top-level LLM memory and context settings."""

    keep_alive: str | int = "2m"
    num_ctx: int = Field(default=4096, ge=256)


class LLMBackendEntry(BaseModel):
    """Configuration for a single LLM backend plugin."""

    model_config = ConfigDict(extra="allow")

    factory: str
    model: str = "llama3.2:3b"
    host: str = "http://localhost:11434"
    keep_alive: str | int = "2m"
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    num_ctx: int = Field(default=4096, ge=256)


class LLMPluginsSection(BaseModel):
    """LLM plugin selection and per-backend settings."""

    model_config = ConfigDict(extra="allow")

    active: str = "ollama"

    def get_backend_configs(self) -> dict[str, LLMBackendEntry]:
        """Return validated backend configuration entries keyed by plugin name."""
        extras = self.model_extra or {}
        entries: dict[str, LLMBackendEntry] = {}
        for key, value in extras.items():
            if isinstance(value, dict):
                entries[key] = LLMBackendEntry.model_validate(value)
        return entries


class SearchPluginsSection(BaseModel):
    """Search plugin selection (legacy compatibility section)."""

    model_config = ConfigDict(extra="allow")
    active: str = ""


class ToolsPluginsSection(BaseModel):
    """Tool plugin selection (populated in later phases)."""

    model_config = ConfigDict(extra="allow")
    enabled: list[str] = Field(default_factory=list)


class PluginsSection(BaseModel):
    """Root plugin configuration."""

    llm: LLMPluginsSection = Field(default_factory=LLMPluginsSection)
    search: SearchPluginsSection = Field(default_factory=SearchPluginsSection)
    tools: ToolsPluginsSection = Field(default_factory=ToolsPluginsSection)


class SearchProviderEntry(BaseModel):
    """Configuration for a search provider plugin."""

    model_config = ConfigDict(extra="allow")

    factory: str
    max_results: int = Field(default=3, ge=1, le=10)


class SearchSection(BaseModel):
    """Web search, reader, and cache settings."""

    provider: str = "ddg"
    max_results: int = Field(default=3, ge=1, le=10)
    page_chars: int = Field(default=1500, ge=100)
    timeout: float = Field(default=8.0, gt=0.0)
    max_page_bytes: int = Field(default=1_048_576, ge=1024)
    cache_ttl: int = Field(default=600, ge=0)
    providers: dict[str, SearchProviderEntry] = Field(default_factory=dict)


class RouterSection(BaseModel):
    """Rule-based and LLM-fallback router settings."""

    use_llm_fallback: bool = False
    keywords: list[str] = Field(
        default_factory=lambda: [
            "latest",
            "news",
            "today",
            "now",
            "current",
            "currently",
            "price",
            "weather",
            "score",
            "recent",
            "this week",
            "this month",
            "this year",
            "stock",
            "exchange rate",
            "release date",
        ]
    )


class CharacterSection(BaseModel):
    """Expressive face, hands, and micro-behavior settings for desktop character."""

    expressions: bool = True
    hands: bool = True
    cursor_follow: bool = True
    gesture_while_talking: bool = True
    mouth_sync: bool = True
    reduce_motion: bool = False


class PanelSection(BaseModel):
    """Compact desktop chat panel size, scaling, mini mode, and opacity."""

    width: int = Field(default=300, ge=260, le=480)
    height: int = Field(default=380, ge=300, le=640)
    font_size: int = Field(default=12, ge=10, le=18)
    scale: float = Field(default=1.0, ge=0.75, le=1.5)
    mini_mode: bool = False
    auto_mini: bool = False
    opacity: float = Field(default=1.0, ge=0.85, le=1.0)


class DesktopSection(BaseModel):
    """Desktop character, positioning, motion, and theme settings."""

    character_size: int = Field(default=96, ge=48, le=256)
    always_on_top: bool = True
    start_position: str = "bottom-right"
    sleep_after_seconds: int = Field(default=120, ge=10)
    reduce_motion: bool | str = "auto"
    theme: str = "system"
    greet_on_start: bool = True
    autostart: bool = False
    character: CharacterSection = Field(default_factory=CharacterSection)
    panel: PanelSection = Field(default_factory=PanelSection)

    @field_validator("theme")
    @classmethod
    def validate_theme(cls, value: str) -> str:
        lower = value.strip().lower()
        if lower not in {"system", "light", "dark"}:
            raise ValueError("desktop.theme must be one of 'system', 'light', 'dark'.")
        return lower


class StatsSection(BaseModel):
    """Live desktop stats view sampling and threshold settings."""

    enabled: bool = True
    interval_seconds: int = Field(default=2, ge=1, le=60)
    history_samples: int = Field(default=60, ge=10, le=300)
    high_memory_percent: int = Field(default=90, ge=50, le=99)


def _validate_hhmm(value: str) -> str:
    cleaned = value.strip()
    parts = cleaned.split(":")
    if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        raise ValueError(f"Expected HH:MM time string, got '{value}'.")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid HH:MM time '{value}'.")
    return f"{hour:02d}:{minute:02d}"


class WellnessSection(BaseModel):
    """Local water and break reminder settings."""

    enabled: bool = True
    active_start: str = "09:00"
    active_end: str = "22:00"
    quiet_start: str = "22:30"
    quiet_end: str = "08:30"
    water_goal: int = Field(default=8, ge=1, le=24)
    jitter_minutes: int = Field(default=5, ge=0, le=30)
    snooze_minutes: int = Field(default=10, ge=1, le=120)
    os_notifications: bool = True
    sound: bool = False
    eye_rest: bool = False
    daily_summary: bool = True

    @field_validator("active_start", "active_end", "quiet_start", "quiet_end")
    @classmethod
    def check_hhmm(cls, value: str) -> str:
        return _validate_hhmm(value)


class MemorySection(BaseModel):
    """Local SQLite FTS5 long-term memory retrieval and extraction settings."""

    enabled: bool = True
    max_retrieved: int = Field(default=3, ge=1, le=10)
    token_budget: int = Field(default=250, ge=50, le=1000)
    extract_on_exit: bool = True
    min_score: float = Field(default=0.3, ge=0.0, le=1.0)


class TasksSection(BaseModel):
    """Local SQLite tasks and notes configuration."""

    enabled: bool = True
    default_list: str = "Inbox"
    remind_before_minutes: int = Field(default=0, ge=0, le=1440)


class BriefingSection(BaseModel):
    """On-demand daily briefing settings (no background fetching)."""

    enabled: bool = True
    city: str = ""
    units: str = "metric"
    news_topics: list[str] = Field(default_factory=lambda: ["technology", "world"])
    use_llm_polish: bool = False
    auto_show: bool = False

    @field_validator("units")
    @classmethod
    def validate_units(cls, value: str) -> str:
        clean = value.strip().lower()
        if clean not in {"metric", "imperial"}:
            raise ValueError("briefing.units must be 'metric' or 'imperial'.")
        return clean


class ToolsSection(BaseModel):
    """Safe local system tools, allowlists, and permission settings."""

    enabled: bool = True
    allowed_folders: list[str] = Field(default_factory=lambda: ["~/Documents/Friday"])
    allowed_apps: list[str] = Field(default_factory=list)
    require_confirmation: bool = True
    native_tool_calling: bool = False
    enabled_tools: list[str] = Field(default_factory=lambda: ["system_info", "set_timer"])
    always_allowed_tools: list[str] = Field(default_factory=list)


class WorkspaceSection(BaseModel):
    """Allowlisted apps and URLs for the 'start my workday' skill."""

    apps: list[str] = Field(default_factory=list)
    urls: list[str] = Field(default_factory=list)


class GitSection(BaseModel):
    """Allowlisted local git repositories for the read-only git inspector skill."""

    repositories: list[str] = Field(default_factory=list)


class AssistantConfig(BaseModel):
    """Validated root configuration model."""

    app: AppSection = Field(default_factory=AppSection)
    persona: PersonaSection = Field(default_factory=PersonaSection)
    greetings: GreetingsSection = Field(default_factory=GreetingsSection)
    smalltalk: SmalltalkSection = Field(default_factory=SmalltalkSection)
    llm: LLMSection = Field(default_factory=LLMSection)
    plugins: PluginsSection = Field(default_factory=PluginsSection)
    search: SearchSection = Field(default_factory=SearchSection)
    router: RouterSection = Field(default_factory=RouterSection)
    desktop: DesktopSection = Field(default_factory=DesktopSection)
    stats: StatsSection = Field(default_factory=StatsSection)
    wellness: WellnessSection = Field(default_factory=WellnessSection)
    memory: MemorySection = Field(default_factory=MemorySection)
    tasks: TasksSection = Field(default_factory=TasksSection)
    briefing: BriefingSection = Field(default_factory=BriefingSection)
    tools: ToolsSection = Field(default_factory=ToolsSection)
    workspace: WorkspaceSection = Field(default_factory=WorkspaceSection)
    git: GitSection = Field(default_factory=GitSection)


def build_system_prompt(persona_name: str) -> str:
    """Build the default chat system prompt using the configured persona name."""
    return (
        f"You are {persona_name}, a friendly, casual, concise assistant. "
        "If you don't know, say so."
    )


def parse_keep_alive_seconds(keep_alive: str | int) -> float | None:
    """Convert Ollama keep_alive (e.g., '2m', '30s', '1h', 120) to seconds."""
    if isinstance(keep_alive, int):
        return float(keep_alive) if keep_alive > 0 else None
    raw = str(keep_alive).strip().lower()
    if not raw or raw in {"0", "0s"}:
        return None
    if raw == "-1":
        return None
    multipliers = {"s": 1.0, "m": 60.0, "h": 3600.0}
    unit = raw[-1]
    if unit in multipliers and raw[:-1].replace(".", "", 1).isdigit():
        return float(raw[:-1]) * multipliers[unit]
    if raw.replace(".", "", 1).isdigit():
        return float(raw)
    return None


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` onto ``base`` without mutating inputs."""
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as f:
        data = tomllib.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected TOML table at root of {path}")
    return data


def load_config(
    default_path: Path | None = None,
    user_config_path: Path | None = None,
) -> AssistantConfig:
    """Load default TOML config, merge user overrides if present, and validate."""
    base_path = default_path or DEFAULT_CONFIG_PATH
    if not base_path.is_file():
        raise FileNotFoundError(f"Default config file not found: {base_path}")

    merged = _read_toml(base_path)

    if user_config_path is None:
        app_name = str(merged.get("app", {}).get("name", "friday"))
        user_config_path = get_app_paths(app_name).user_config_file

    user_data: dict[str, Any] = {}
    if user_config_path.is_file():
        user_data = _read_toml(user_config_path)
        merged = deep_merge(merged, user_data)

    # Propagate [llm] keep_alive/num_ctx overrides to the active plugin entry
    # unless the user config explicitly overrode that plugin entry directly.
    user_llm = user_data.get("llm")
    if isinstance(user_llm, dict):
        active_name = str(merged.get("plugins", {}).get("llm", {}).get("active", "ollama"))
        active_entry = merged.get("plugins", {}).get("llm", {}).get(active_name)
        user_active_entry = (
            user_data.get("plugins", {}).get("llm", {}).get(active_name, {})
        )
        if isinstance(active_entry, dict):
            for key in ("keep_alive", "num_ctx"):
                if key in user_llm and key not in user_active_entry:
                    active_entry[key] = user_llm[key]

    return AssistantConfig.model_validate(merged)


def _update_toml_section(
    user_config_path: Path,
    section: str,
    updates: dict[str, str],
) -> None:
    """Safely update or append key/value pairs inside ``[section]`` of a user TOML file."""
    existing = ""
    if user_config_path.is_file():
        existing = user_config_path.read_text(encoding="utf-8")

    lines = existing.splitlines()
    out_lines: list[str] = []
    in_section = False
    found_section = False
    written: set[str] = set()
    target_header = f"[{section}]"

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_section:
                for key, val in updates.items():
                    if key not in written:
                        out_lines.append(f"{key} = {val}")
                        written.add(key)
                in_section = False
            if stripped == target_header:
                found_section = True
                in_section = True
            out_lines.append(line)
            continue

        if in_section and "=" in stripped:
            lhs = stripped.split("=", 1)[0].strip()
            if lhs in updates:
                out_lines.append(f"{lhs} = {updates[lhs]}")
                written.add(lhs)
                continue
        out_lines.append(line)

    if in_section:
        for key, val in updates.items():
            if key not in written:
                out_lines.append(f"{key} = {val}")
    elif not found_section:
        if out_lines and out_lines[-1].strip():
            out_lines.append("")
        out_lines.append(target_header)
        for key, val in updates.items():
            out_lines.append(f"{key} = {val}")

    user_config_path.parent.mkdir(parents=True, exist_ok=True)
    user_config_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def save_panel_config(
    user_config_path: Path,
    *,
    width: int,
    height: int,
    mini_mode: bool | None = None,
) -> None:
    """Persist ``[desktop.panel]`` size/mini_mode into user TOML config safely."""
    clamped_w = max(260, min(480, int(width)))
    clamped_h = max(300, min(640, int(height)))
    updates: dict[str, str] = {
        "width": str(clamped_w),
        "height": str(clamped_h),
    }
    if mini_mode is not None:
        updates["mini_mode"] = "true" if mini_mode else "false"
    _update_toml_section(user_config_path, "desktop.panel", updates)


def save_persona_config(
    user_config_path: Path,
    *,
    address_names: list[str],
    address_mode: str,
    address_frequency: str,
) -> None:
    """Persist ``[persona]`` addressing settings into user TOML config safely."""
    updates = {
        "address_names": json.dumps(list(address_names), ensure_ascii=False),
        "address_mode": json.dumps(address_mode),
        "address_frequency": json.dumps(address_frequency),
    }
    _update_toml_section(user_config_path, "persona", updates)


def save_memory_config(user_config_path: Path, *, enabled: bool) -> None:
    """Persist ``[memory]`` enabled toggle into user TOML config safely."""
    _update_toml_section(
        user_config_path,
        "memory",
        {"enabled": "true" if enabled else "false"},
    )


def save_briefing_config(
    user_config_path: Path,
    *,
    city: str | None = None,
    units: str | None = None,
) -> None:
    """Persist ``[briefing]`` city/units into user TOML config safely."""
    updates: dict[str, str] = {}
    if city is not None:
        updates["city"] = json.dumps(" ".join(city.strip().split()), ensure_ascii=False)
    if units is not None:
        norm = "imperial" if units.strip().lower() == "imperial" else "metric"
        updates["units"] = json.dumps(norm)
    if updates:
        _update_toml_section(user_config_path, "briefing", updates)


def save_tools_config(
    user_config_path: Path,
    *,
    allowed_folders: list[str] | None = None,
    allowed_apps: list[str] | None = None,
    enabled_tools: list[str] | None = None,
    always_allowed_tools: list[str] | None = None,
) -> None:
    """Persist ``[tools]`` allowlists and toggles into user TOML config safely."""
    updates: dict[str, str] = {}
    if allowed_folders is not None:
        updates["allowed_folders"] = json.dumps(list(allowed_folders), ensure_ascii=False)
    if allowed_apps is not None:
        updates["allowed_apps"] = json.dumps(list(allowed_apps), ensure_ascii=False)
    if enabled_tools is not None:
        updates["enabled_tools"] = json.dumps(list(enabled_tools), ensure_ascii=False)
    if always_allowed_tools is not None:
        updates["always_allowed_tools"] = json.dumps(list(always_allowed_tools), ensure_ascii=False)
    if updates:
        _update_toml_section(user_config_path, "tools", updates)


class ConfigReloader:
    """On-demand mtime config reloader (no file-watcher threads or polling)."""

    def __init__(self, user_config_path: Path | None) -> None:
        self.user_config_path = user_config_path
        self._last_mtime: float | None = self._read_mtime()

    def _read_mtime(self) -> float | None:
        if self.user_config_path is None or not self.user_config_path.is_file():
            return None
        try:
            return self.user_config_path.stat().st_mtime
        except OSError:
            return None

    def reload_if_changed(self) -> AssistantConfig | None:
        """Return reloaded ``AssistantConfig`` if ``user_config_path`` changed on disk, else None."""
        current = self._read_mtime()
        if current is None or current == self._last_mtime:
            return None
        self._last_mtime = current
        try:
            return load_config(user_config_path=self.user_config_path)
        except Exception:
            return None
