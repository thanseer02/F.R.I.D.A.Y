"""Application lifecycle container tying config, logging, registry, and event bus."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from friday.core.config import AssistantConfig, load_config, parse_keep_alive_seconds
from friday.core.events import Event, EventBus
from friday.core.logger import create_logger
from friday.core.registry import PluginRegistry
from friday.interfaces.llm import LLMBackend
from friday.interfaces.memory import MemoryStore
from friday.interfaces.search import SearchProvider
from friday.platform.paths import AppPaths, get_app_paths, migrate_legacy_app_data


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
        self._idle_handle: asyncio.TimerHandle | None = None
        self._idle_task: asyncio.Task[None] | None = None

    @classmethod
    def from_config_files(
        cls,
        default_path: Path | None = None,
        user_config_path: Path | None = None,
    ) -> AppLifecycle:
        """Migrate legacy `assistant` folders if needed, then load TOML config."""
        if user_config_path is None:
            migrate_legacy_app_data()
        cfg = load_config(default_path=default_path, user_config_path=user_config_path)
        return cls(cfg)

    def register_configured_plugins(self) -> None:
        """Register plugins declared in config without importing or instantiating them."""
        for name, entry in self.config.plugins.llm.get_backend_configs().items():
            kwargs = entry.model_dump(exclude={"factory"})
            self.registry.register_plugin("llm", name, entry.factory, kwargs=kwargs)

        for name, entry in self.config.search.providers.items():
            kwargs = entry.model_dump(exclude={"factory"})
            self.registry.register_plugin("search", name, entry.factory, kwargs=kwargs)

        self.registry.register_plugin(
            "memory",
            "sqlite",
            "friday.plugins.memory.sqlite_store:create_sqlite_memory_store",
            kwargs={"db_path": self.paths.data_dir / "friday_memory.db"},
        )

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

    def get_active_search(self) -> SearchProvider | None:
        """Lazily resolve the configured active search provider if enabled."""
        active_name = self.config.search.provider.strip()
        if not active_name:
            return None
        provider = self.registry.get_plugin("search", active_name)
        if not isinstance(provider, SearchProvider):
            raise TypeError(
                f"Registered plugin 'search:{active_name}' does not implement SearchProvider."
            )
        return provider

    def get_memory_store(self) -> MemoryStore:
        """Lazily resolve the SQLite FTS5 memory store plugin."""
        store = self.registry.get_plugin("memory", "sqlite")
        if not isinstance(store, MemoryStore):
            raise TypeError("Registered plugin 'memory:sqlite' does not implement MemoryStore.")
        return store

    def get_idle_timeout_seconds(self) -> float | None:
        """Return configured keep_alive idle timeout in seconds for active LLM."""
        active_name = self.config.plugins.llm.active
        entry = self.config.plugins.llm.get_backend_configs().get(active_name)
        if entry is None:
            return None
        return parse_keep_alive_seconds(entry.keep_alive)

    def touch_activity(self) -> None:
        """Reset the event-driven idle-unload timer without polling."""
        if self._idle_handle is not None:
            self._idle_handle.cancel()
            self._idle_handle = None

        timeout = self.get_idle_timeout_seconds()
        if timeout is None:
            return

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        def _trigger_unload() -> None:
            self._idle_handle = None
            self._idle_task = loop.create_task(self._unload_loaded_llms())

        self._idle_handle = loop.call_later(timeout, _trigger_unload)

    async def _unload_loaded_llms(self) -> None:
        for backend in self.registry.get_loaded_plugins("llm"):
            if isinstance(backend, LLMBackend):
                await backend.unload()
        await self.events.publish(Event(name="llm.idle_unloaded"))

    async def shutdown(self) -> None:
        """Cancel idle timers, unload LLM backends, and emit shutdown event."""
        if self._idle_handle is not None:
            self._idle_handle.cancel()
            self._idle_handle = None
        if self._idle_task is not None and not self._idle_task.done():
            await self._idle_task
            self._idle_task = None

        for backend in self.registry.get_loaded_plugins("llm"):
            if isinstance(backend, LLMBackend):
                await backend.unload()
        if self._started:
            await self.events.publish(Event(name="app.stopped"))
            self._started = False
        self.logger.debug("Application lifecycle stopped.")
