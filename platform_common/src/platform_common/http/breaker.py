"""Circuit breaker — per upstream, closed / open / half-open.

State machine:

  CLOSED ── consecutive_failures ≥ failure_threshold ──► OPEN
  OPEN   ── now > opened_at + reset_after_sec ──► HALF_OPEN
  HALF_OPEN ── probe succeeds ──► CLOSED
  HALF_OPEN ── probe fails ──► OPEN (clock resets)

The breaker is per upstream identifier (e.g. "user-service",
"third-party-stripe"). The api-gateway holds one per route group; the
task-service holds one for its external payment provider.

The chaos-controller's narration text explicitly references the
breaker states ("circuit-breaker/api-gateway: state=OPEN") so we model
exactly that shape. The state transitions are observable via the
`Breaker.state` property and a thin `BreakerStateChanged` event for tests.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from typing import TypeVar


class BreakerState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class BreakerOpen(Exception):
    """Raised when the breaker is open and the call is rejected fast."""


T = TypeVar("T")


@dataclass
class BreakerStateChange:
    target: str
    from_state: BreakerState
    to_state: BreakerState
    at_unix: float


class CircuitBreaker:
    """One breaker per upstream target.

    Failure counts are intentionally not exponentially weighted — we want
    to count `failure_threshold` *consecutive* failures so that an
    intermittent blip doesn't trip the breaker. Production tuning belongs
    in the service config.
    """

    def __init__(
        self,
        target: str,
        *,
        failure_threshold: int = 5,
        reset_after_sec: float = 30.0,
        on_change: Callable[[BreakerStateChange], None] | None = None,
    ) -> None:
        self.target = target
        self._threshold = failure_threshold
        self._reset = reset_after_sec
        self._on_change = on_change

        self._state = BreakerState.CLOSED
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._lock = asyncio.Lock()

    @property
    def state(self) -> BreakerState:
        # No lock: state is a single attribute read, atomic in CPython.
        # Callers that need a consistent snapshot use `call_through`.
        return self._state

    async def call_through(self, fn: Callable[[], Awaitable[T]]) -> T:
        """Run `fn` if allowed; otherwise raise `BreakerOpen`.

        Failures (exceptions raised by `fn`) feed the failure counter;
        successes reset it.
        """
        await self._maybe_promote_from_open()
        if self._state is BreakerState.OPEN:
            raise BreakerOpen(f"{self.target}: breaker open")

        try:
            result = await fn()
        except Exception:
            await self._record_failure()
            raise
        else:
            await self._record_success()
            return result

    async def _maybe_promote_from_open(self) -> None:
        if self._state is not BreakerState.OPEN or self._opened_at is None:
            return
        if time.time() - self._opened_at >= self._reset:
            async with self._lock:
                # Re-check under lock — two callers could race here.
                if self._state is BreakerState.OPEN and self._opened_at is not None:
                    if time.time() - self._opened_at >= self._reset:
                        self._transition(BreakerState.HALF_OPEN)

    async def _record_success(self) -> None:
        async with self._lock:
            self._consecutive_failures = 0
            if self._state in (BreakerState.HALF_OPEN, BreakerState.OPEN):
                self._transition(BreakerState.CLOSED)

    async def _record_failure(self) -> None:
        async with self._lock:
            if self._state is BreakerState.HALF_OPEN:
                self._transition(BreakerState.OPEN)
                self._opened_at = time.time()
                return
            self._consecutive_failures += 1
            if self._consecutive_failures >= self._threshold:
                self._transition(BreakerState.OPEN)
                self._opened_at = time.time()

    def _transition(self, to: BreakerState) -> None:
        if to == self._state:
            return
        change = BreakerStateChange(
            target=self.target,
            from_state=self._state,
            to_state=to,
            at_unix=time.time(),
        )
        self._state = to
        if to is BreakerState.CLOSED:
            self._consecutive_failures = 0
            self._opened_at = None
        if self._on_change is not None:
            try:
                self._on_change(change)
            except Exception:  # noqa: BLE001
                pass  # observers are best-effort
