"""Unit tests for lazy plugin registration and retrieval."""

from __future__ import annotations

import pytest

from assistant.core.registry import PluginRegistry


def test_registry_lazy_instantiation_and_caching() -> None:
    registry = PluginRegistry()
    calls = 0

    def make_plugin() -> dict[str, str]:
        nonlocal calls
        calls += 1
        return {"status": "ready"}

    registry.register_plugin("llm", "fake", make_plugin)

    # Factory must NOT run at registration time.
    assert calls == 0
    assert not registry.is_loaded("llm", "fake")

    first = registry.get_plugin("llm", "fake")
    second = registry.get_plugin("llm", "fake")

    assert calls == 1
    assert registry.is_loaded("llm", "fake")
    assert first is second


def test_registry_missing_plugin_raises_key_error() -> None:
    registry = PluginRegistry()
    with pytest.raises(KeyError):
        registry.get_plugin("llm", "does-not-exist")


def test_registry_dotted_factory_is_not_imported_until_get_plugin() -> None:
    registry = PluginRegistry()
    # Non-existent module path must NOT raise during registration (lazy import).
    registry.register_plugin("llm", "lazy_bad", "nonexistent_pkg_xyz.mod:Factory")
    assert not registry.is_loaded("llm", "lazy_bad")

    with pytest.raises(ModuleNotFoundError):
        registry.get_plugin("llm", "lazy_bad")
