"""WebSocket fan-out hub.

Connected clients subscribe; the consumer / direct enqueue pushes events
through `publish`, which fans out to every subscriber. The hub holds
weak per-connection queues so a slow client can't backlog the whole hub —
if a queue overflows, that one client gets disconnected.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


@dataclass(eq=False)  # identity hash — each WS connection is its own entry
class _Subscriber:
    ws: WebSocket
    queue: asyncio.Queue[dict[str, Any]] = field(default_factory=lambda: asyncio.Queue(maxsize=128))


class Broadcaster:
    def __init__(self) -> None:
        self._subs: set[_Subscriber] = set()
        self._lock = asyncio.Lock()

    async def register(self, ws: WebSocket) -> _Subscriber:
        sub = _Subscriber(ws=ws)
        async with self._lock:
            self._subs.add(sub)
        return sub

    async def unregister(self, sub: _Subscriber) -> None:
        async with self._lock:
            self._subs.discard(sub)

    async def publish(self, event: dict[str, Any]) -> int:
        """Drop into every subscriber's queue. Returns the count delivered.

        A slow subscriber whose queue is full gets evicted — the dropped
        client is preferable to backpressure that affects every other
        client's freshness.
        """
        delivered = 0
        async with self._lock:
            subs = list(self._subs)
        for sub in subs:
            try:
                sub.queue.put_nowait(event)
                delivered += 1
            except asyncio.QueueFull:
                logger.warning("subscriber queue full — evicting one client")
                await self.unregister(sub)
                try:
                    await sub.ws.close(code=1011)
                except Exception:  # noqa: BLE001
                    pass
        return delivered

    def subscriber_count(self) -> int:
        return len(self._subs)
