"""Bulkhead: bounded concurrency around an upstream.

A bulkhead caps the number of in-flight calls to one target so a slow
upstream can't drain the caller's whole worker pool. The gateway holds
one bulkhead per upstream; the chaos-controller's `slow_network`
scenario narrates exactly this:

    "api-gateway: bulkhead pool-task-service saturated (32/32)"

Two behaviours when saturated, picked at construction:
    * BLOCK — wait up to `acquire_timeout_sec`, then raise BulkheadFull
    * REJECT — raise BulkheadFull immediately
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from enum import Enum
from typing import TypeVar


class SaturationPolicy(str, Enum):
    BLOCK = "block"
    REJECT = "reject"


class BulkheadFull(Exception):
    """Raised when the bulkhead is full and no slot frees in time."""


T = TypeVar("T")


class Bulkhead:
    def __init__(
        self,
        name: str,
        *,
        max_concurrent: int,
        policy: SaturationPolicy = SaturationPolicy.BLOCK,
        acquire_timeout_sec: float = 1.0,
    ) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        self.name = name
        self._policy = policy
        self._timeout = acquire_timeout_sec
        self._sem = asyncio.Semaphore(max_concurrent)
        self._capacity = max_concurrent

    @property
    def in_flight(self) -> int:
        # Semaphore exposes the *remaining* slot count via its internal
        # _value attribute. Reading it is harmless and gives observability.
        return self._capacity - self._sem._value  # type: ignore[attr-defined]

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        if self._policy is SaturationPolicy.REJECT:
            if not self._sem.locked() and self._sem._value > 0:  # type: ignore[attr-defined]
                # Fast path — capacity available right now.
                acquired = await self._try_acquire_nowait()
            else:
                acquired = False
            if not acquired:
                raise BulkheadFull(f"{self.name}: no slots available (REJECT)")
        else:
            try:
                await asyncio.wait_for(self._sem.acquire(), timeout=self._timeout)
            except asyncio.TimeoutError as e:
                raise BulkheadFull(f"{self.name}: acquire timeout") from e
        try:
            yield
        finally:
            self._sem.release()

    async def _try_acquire_nowait(self) -> bool:
        try:
            await asyncio.wait_for(self._sem.acquire(), timeout=0)
        except asyncio.TimeoutError:
            return False
        return True

    async def call_through(self, fn: Callable[[], Awaitable[T]]) -> T:
        async with self.slot():
            return await fn()
