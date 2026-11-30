"""TOML configuration loading, user override merging, and Pydantic validation."""

from __future__ import annotations

from pathlib import Path
import tomllib
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from assistant.platform.paths import get_app_paths

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "default.toml"
VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


class AppSection(BaseModel):
    """Top-level application settings."""

    name: str = "assistant"
    log_level: str = "INFO"
    structured_logs: bool = False

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        upper = value.upper()
        if upper not in VALID_LOG_LEVELS:
            raise ValueError(f"log_level must be one of {sorted(VALID_LOG_LEVELS)}, got '{value}'")
        return upper


class LLMBackendEntry(BaseModel):
    """Configuration for a single LLM backend plugin."""

    model_config = ConfigDict(extra="allow")

    factory: str
    model: str = "llama3.2:3b"
    host: str = "http://localhost:11434"
    keep_alive: str | int = "2m"
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)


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
    """Search plugin selection (populated in later phases)."""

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


class AssistantConfig(BaseModel):
    """Validated root configuration model."""

    app: AppSection = Field(default_factory=AppSection)
    plugins: PluginsSection = Field(default_factory=PluginsSection)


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
    """Load default TOML config, merge user overrides if present, and validate.

    If ``user_config_path`` is omitted, resolves the user override file inside
    the OS-standard ``platformdirs`` config directory.
    """
    base_path = default_path or DEFAULT_CONFIG_PATH
    if not base_path.is_file():
        raise FileNotFoundError(f"Default config file not found: {base_path}")

    merged = _read_toml(base_path)

    if user_config_path is None:
        app_name = str(merged.get("app", {}).get("name", "assistant"))
        user_config_path = get_app_paths(app_name).user_config_file

    if user_config_path.is_file():
        user_data = _read_toml(user_config_path)
        merged = deep_merge(merged, user_data)

    return AssistantConfig.model_validate(merged)
