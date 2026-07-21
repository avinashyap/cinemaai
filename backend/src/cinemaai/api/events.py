"""Orchestration event bus — SSE fan-out to every connected client.

The UI's engine emits structured orchestration events (task_started,
agent_active, timeline_updated, …). AtlasOS posts them to /api/orchestrate/emit
and every subscriber receives them over /api/orchestrate/stream.

Each subscriber gets its own bounded queue. A slow or stalled client therefore
cannot apply backpressure to the publisher or to its peers — if a queue fills,
that one subscriber drops events and everyone else is unaffected. The Node
version wrote synchronously to every socket, so one wedged client could stall
the emit path for all of them.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

log = logging.getLogger("cinemaai.events")

_QUEUE_MAXSIZE = 256


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=_QUEUE_MAXSIZE)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def publish(self, event: dict[str, Any]) -> None:
        """Fan out to every subscriber. Never blocks, never raises."""
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                log.warning(
                    "orchestration subscriber queue full — dropping event %s",
                    event.get("type"))

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)


event_bus = EventBus()
