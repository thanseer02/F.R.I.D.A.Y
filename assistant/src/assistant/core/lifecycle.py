"""Application lifecycle container tying config, logging, registry, and event bus."""

from __future__ import annotations

import logging
from pathlib import Path

from assistant.core.config import AssistantConfig, load_config
from assistant.core.events import Event, EventBus
from assistant.core.logger import create_logger
from assistant.core.registry import PluginRegistry
from assistant.interfaces.llm import LLMBackend
from assistant.platform.paths import AppPaths, get_app_paths


class AppLifecycle:
    """Owns runtime dependencies and manages lazy startup & clean shutdown."""

    def __init__(
        self,
        config: AssistantConfig,
        *,
        paths: AppPaths | None = None,
        logger: logging.Logger | None = None,
        registry: PluginRegistry | None = None,
        events: EventBus | None = None,
    ) -> None:
        self.config = config
        self.paths = paths or get_app_paths(config.app.name)
        self.logger = logger or create_logger(
            name=config.app.name,
            level=config.app.log_level,
            log_dir=self.paths.log_dir,
            structured=config.app.structured_logs,
        )
        self.registry = registry or PluginRegistry()
        self.events = events or EventBus()
        self._started = False

    @classmethod
    def from_config_files(
        cls,
        default_path: Path | None = None,
        user_config_path: Path | None = None,
    ) -> AppLifecycle:
        """Construct an AppLifecycle from TOML configuration files."""
        cfg = load_config(default_path=default_path, user_config_path=user_config_path)
        return cls(cfg)

    def register_configured_plugins(self) -> None:
        """Register plugins declared in config without importing or instantiating them."""
        for name, entry in self.config.plugins.llm.get_backend_configs().items():
            kwargs = entry.model_dump(exclude={"factory"})
            self.registry.register_plugin("llm", name, entry.factory, kwargs=kwargs)

    async def startup(self) -> None:
        """Register configured plugins and emit startup event."""
        if self._started:
            return
        self.register_configured_plugins()
        self._started = True
        await self.events.publish(Event(name="app.started"))
        self.logger.debug("Application lifecycle started.")

    def get_active_llm(self) -> LLMBackend:
        """Lazily resolve the configured active LLM backend plugin."""
        active_name = self.config.plugins.llm.active
        backend = self.registry.get_plugin("llm", active_name)
        if not isinstance(backend, LLMBackend):
            raise TypeError(
                f"Registered plugin 'llm:{active_name}' does not implement LLMBackend."
            )
        return backend

    async def shutdown(self) -> None:
        """Unload any instantiated LLM backends and emit shutdown event."""
        for backend in self.registry.get_loaded_plugins("llm"):
            if isinstance(backend, LLMBackend):
                await backend.unload()
        if self._started:
            await self.events.publish(Event(name="app.stopped"))
            self._started = False
        self.logger.debug("Application lifecycle stopped.")
