"""Core infrastructure: config, logging, plugin registry, event bus, lifecycle."""

from __future__ import annotations

from friday.core.chat_engine import ChatEngine, ChatEvent
from friday.core.config import AssistantConfig, build_system_prompt, load_config
from friday.core.events import Event, EventBus
from friday.core.lifecycle import AppLifecycle
from friday.core.logger import create_logger
from friday.core.registry import PluginRegistry

__all__ = [
    "AppLifecycle",
    "AssistantConfig",
    "ChatEngine",
    "ChatEvent",
    "Event",
    "EventBus",
    "PluginRegistry",
    "build_system_prompt",
    "create_logger",
    "load_config",
]
