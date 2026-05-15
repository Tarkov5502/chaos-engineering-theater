"""Service Bus consumer with an in-memory fallback.

For docker-compose / dev / tests we use the in-memory `LocalBus` so
nothing depends on Azure to come up. Production swaps in
`AzureServiceBusConsumer`.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from .broadcaster import Broadcaster

logger = logging.getLogger(__name__)


class Consumer(Protocol):
    async def start(self, broadcaster: Broadcaster) -> None: ...
    async def stop(self) -> None: ...
    async def enqueue(self, event: dict[str, Any]) -> None: ...


@dataclass
class LocalBus:
    """In-memory consumer. The same instance is the producer side too;
    the test / dev path calls `enqueue` directly."""

    _q: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    _task: asyncio.Task[None] | None = None

    async def start(self, broadcaster: Broadcaster) -> None:
        async def pump() -> None:
            while True:
                event = await self._q.get()
                await broadcaster.publish(event)

        self._task = asyncio.create_task(pump())

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def enqueue(self, event: dict[str, Any]) -> None:
        await self._q.put(event)
