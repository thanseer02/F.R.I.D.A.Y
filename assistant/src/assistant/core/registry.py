"""Lazy plugin registry decoupled from concrete plugin implementations."""

from __future__ import annotations

from collections.abc import Callable
import importlib
from typing import Any

PluginFactory = Callable[[], Any]


def load_factory_from_path(dotted_path: str) -> Callable[..., Any]:
    """Import a callable or class from a ``module.path:symbol`` string."""
    if ":" not in dotted_path:
        raise ValueError(
            f"Invalid plugin factory path '{dotted_path}'. Expected 'module.path:Symbol'."
        )
    module_name, symbol_name = dotted_path.split(":", maxsplit=1)
    module = importlib.import_module(module_name)
    factory = getattr(module, symbol_name)
    if not callable(factory):
        raise TypeError(f"Imported symbol '{dotted_path}' is not callable.")
    return factory


class PluginRegistry:
    """Instance-scoped registry supporting lazy plugin instantiation."""

    def __init__(self) -> None:
        self._factories: dict[tuple[str, str], PluginFactory] = {}
        self._instances: dict[tuple[str, str], Any] = {}

    def register_plugin(
        self,
        kind: str,
        name: str,
        factory: PluginFactory | str,
        *,
        kwargs: dict[str, Any] | None = None,
    ) -> None:
        """Register a plugin factory or dotted import path without instantiating it."""
        key = (kind, name)
        if isinstance(factory, str):
            factory_path = factory
            extra_kwargs = dict(kwargs or {})

            def _lazy_import_factory() -> Any:
                target = load_factory_from_path(factory_path)
                return target(**extra_kwargs)

            self._factories[key] = _lazy_import_factory
        else:
            if not callable(factory):
                raise TypeError(f"Plugin factory for {kind}:{name} must be callable or str.")
            if kwargs:
                extra_kwargs = dict(kwargs)
                self._factories[key] = lambda: factory(**extra_kwargs)
            else:
                self._factories[key] = factory

        # Clear any stale cached instance if re-registered.
        self._instances.pop(key, None)

    def get_plugin(self, kind: str, name: str) -> Any:
        """Return the plugin instance, lazily instantiating it on first access."""
        key = (kind, name)
        if key in self._instances:
            return self._instances[key]
        if key not in self._factories:
            raise KeyError(f"Plugin '{kind}:{name}' is not registered.")
        instance = self._factories[key]()
        self._instances[key] = instance
        return instance

    def is_loaded(self, kind: str, name: str) -> bool:
        """Return True if the plugin has already been instantiated."""
        return (kind, name) in self._instances

    def get_loaded_plugins(self, kind: str | None = None) -> list[Any]:
        """Return all currently instantiated plugin objects (optionally filtered by kind)."""
        if kind is None:
            return list(self._instances.values())
        return [
            inst for (inst_kind, _), inst in self._instances.items() if inst_kind == kind
        ]

    def list_registered(self, kind: str | None = None) -> list[tuple[str, str]]:
        """List registered ``(kind, name)`` keys."""
        if kind is None:
            return list(self._factories.keys())
        return [key for key in self._factories if key[0] == kind]
