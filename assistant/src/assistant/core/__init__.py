"""Core infrastructure: config, logging, plugin registry, event bus, lifecycle."""

from __future__ import annotations

from assistant.core.config import AssistantConfig, load_config
from assistant.core.events import Event, EventBus
from assistant.core.lifecycle import AppLifecycle
from assistant.core.logger import create_logger
from assistant.core.registry import PluginRegistry

__all__ = [
    "AppLifecycle",
    "AssistantConfig",
    "Event",
    "EventBus",
    "PluginRegistry",
    "create_logger",
    "load_config",
]
