"""Event-driven asyncio event bus (zero polling)."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

EventHandler = Callable[["Event"], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Event:
    """Typed event dispatched over the internal asyncio EventBus."""

    name: str
    payload: dict[str, Any] = field(default_factory=dict)


class EventBus:
    """Lightweight, instance-scoped async publish/subscribe event bus."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: EventHandler) -> None:
        """Register an async handler for ``event_name``."""
        if handler not in self._subscribers[event_name]:
            self._subscribers[event_name].append(handler)

    def unsubscribe(self, event_name: str, handler: EventHandler) -> None:
        """Remove a previously registered handler."""
        handlers = self._subscribers.get(event_name)
        if handlers and handler in handlers:
            handlers.remove(handler)

    async def publish(self, event: Event) -> None:
        """Dispatch ``event`` concurrently to all subscribed handlers."""
        handlers = list(self._subscribers.get(event.name, ()))
        if not handlers:
            return
        await asyncio.gather(*(handler(event) for handler in handlers))
