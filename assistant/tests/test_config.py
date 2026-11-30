"""Unit tests for TOML config loading, merging, persona, and Pydantic validation."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError
import pytest

from friday.core.config import DEFAULT_CONFIG_PATH, build_system_prompt, load_config


def test_load_default_config(tmp_path: Path) -> None:
    missing_user_cfg = tmp_path / "nonexistent.toml"
    cfg = load_config(default_path=DEFAULT_CONFIG_PATH, user_config_path=missing_user_cfg)

    assert cfg.app.name == "friday"
    assert cfg.app.log_level == "INFO"
    assert cfg.persona.name == "Friday"
    assert cfg.plugins.llm.active == "ollama"

    backends = cfg.plugins.llm.get_backend_configs()
    assert "ollama" in backends
    assert backends["ollama"].model == "llama3.2:3b"
    assert backends["ollama"].keep_alive == "2m"


def test_user_config_deep_merge_override(tmp_path: Path) -> None:
    user_cfg = tmp_path / "config.toml"
    user_cfg.write_text(
        '[app]\nlog_level = "debug"\n\n[plugins.llm.ollama]\nkeep_alive = "5m"\n',
        encoding="utf-8",
    )

    cfg = load_config(default_path=DEFAULT_CONFIG_PATH, user_config_path=user_cfg)

    assert cfg.app.log_level == "DEBUG"
    backends = cfg.plugins.llm.get_backend_configs()
    assert backends["ollama"].keep_alive == "5m"
    assert backends["ollama"].model == "llama3.2:3b"


def test_invalid_config_raises_pydantic_validation_error(tmp_path: Path) -> None:
    bad_cfg = tmp_path / "bad.toml"
    bad_cfg.write_text('[app]\nlog_level = "VERBOSE"\n', encoding="utf-8")

    with pytest.raises(ValidationError):
        load_config(default_path=DEFAULT_CONFIG_PATH, user_config_path=bad_cfg)


def test_search_and_router_config_defaults_and_override(tmp_path: Path) -> None:
    user_cfg = tmp_path / "config.toml"
    user_cfg.write_text('[search]\ncache_ttl = 120\n', encoding="utf-8")

    cfg = load_config(default_path=DEFAULT_CONFIG_PATH, user_config_path=user_cfg)

    assert cfg.search.provider == "ddg"
    assert cfg.search.max_results == 3
    assert cfg.search.page_chars == 1500
    assert cfg.search.timeout == 8.0
    assert cfg.search.cache_ttl == 120
    assert "ddg" in cfg.search.providers
    assert cfg.router.use_llm_fallback is False
    assert "latest" in cfg.router.keywords


def test_persona_override_in_system_prompt(tmp_path: Path) -> None:
    user_cfg = tmp_path / "config.toml"
    user_cfg.write_text('[persona]\nname = "Friday"\n', encoding="utf-8")

    cfg = load_config(default_path=DEFAULT_CONFIG_PATH, user_config_path=user_cfg)
    prompt = build_system_prompt(cfg.persona.name)

    assert "Friday" in prompt


def test_top_level_llm_settings_propagate_to_active_backend(tmp_path: Path) -> None:
    user_cfg = tmp_path / "config.toml"
    user_cfg.write_text('[llm]\nkeep_alive = "30s"\nnum_ctx = 2048\n', encoding="utf-8")

    cfg = load_config(default_path=DEFAULT_CONFIG_PATH, user_config_path=user_cfg)
    assert cfg.llm.keep_alive == "30s"
    assert cfg.llm.num_ctx == 2048

    ollama_cfg = cfg.plugins.llm.get_backend_configs()["ollama"]
    assert ollama_cfg.keep_alive == "30s"
    assert ollama_cfg.num_ctx == 2048
