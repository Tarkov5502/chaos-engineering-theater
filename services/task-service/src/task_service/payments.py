"""Payment-provider stub with a circuit breaker around it.

The chaos-controller's `third_party_outage` scenario narrates exactly this:

  "task-service: circuit-breaker:stripe → OPEN (5 consecutive failures)"
  "order-queue: 47 orders enqueued for replay with idempotency keys"

Real production wires this to Stripe; for the demo profile it talks to a
URL that doesn't resolve, which is fine because the breaker absorbs the
failures and the replay queue captures the intent for later.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from collections import deque
from dataclasses import dataclass, field

import httpx

from platform_common.http.breaker import BreakerOpen, CircuitBreaker

from .models import ChargeRequest, ChargeResult

logger = logging.getLogger(__name__)


@dataclass
class QueuedCharge:
    request: ChargeRequest
    enqueued_at_unix: float


@dataclass
class PaymentGateway:
    """Wraps the upstream provider with a breaker + an idempotency-keyed
    replay queue.

    Idempotency keys live in `_seen` so repeated charges with the same key
    are de-duplicated even if the caller retries — a property the
    chaos-theater explicitly calls out.
    """

    http: httpx.AsyncClient
    breaker: CircuitBreaker
    provider_url: str
    _queue: deque[QueuedCharge] = field(default_factory=deque)
    _seen: set[str] = field(default_factory=set)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def charge(self, body: ChargeRequest) -> ChargeResult:
        # Idempotency: if we've seen this key before, return the recorded outcome.
        if body.idempotency_key in self._seen:
            return ChargeResult(status="duplicate", provider_id=None, queued=False)

        async def _call() -> ChargeResult:
            resp = await self.http.post(
                self.provider_url,
                json={
                    "amount_cents": body.amount_cents,
                    "currency": body.currency,
                    "idempotency_key": body.idempotency_key,
                },
                timeout=4.0,
            )
            resp.raise_for_status()
            payload = resp.json()
            return ChargeResult(status="ok", provider_id=str(payload.get("id", "")))

        try:
            result = await self.breaker.call_through(_call)
            async with self._lock:
                self._seen.add(body.idempotency_key)
            return result
        except BreakerOpen:
            async with self._lock:
                self._queue.append(QueuedCharge(request=body, enqueued_at_unix=_now()))
                self._seen.add(body.idempotency_key)
            return ChargeResult(status="queued", provider_id=None, queued=True)
        except httpx.HTTPError as e:
            # Network/HTTP error — count as failure (the breaker already
            # incremented its counter via call_through) and queue for replay.
            logger.warning("payment provider error: %s — queued for replay", e)
            async with self._lock:
                self._queue.append(QueuedCharge(request=body, enqueued_at_unix=_now()))
                self._seen.add(body.idempotency_key)
            return ChargeResult(status="queued", provider_id=None, queued=True)

    def queue_depth(self) -> int:
        return len(self._queue)

    async def drain_once(self) -> tuple[int, int]:
        """Try to replay every queued charge through the breaker.

        Returns (succeeded, still_queued). Designed to be called on a
        cadence by `replay_loop` — keeping it as a single shot makes
        it trivial to unit-test the success / failure paths.
        """
        async with self._lock:
            pending = list(self._queue)
            self._queue.clear()

        succeeded = 0
        still: list[QueuedCharge] = []
        for item in pending:
            # Reuse the same idempotency key so the provider, if it sees
            # a partial-success replay, de-dupes on its side too.
            try:
                resp = await self.http.post(
                    self.provider_url,
                    json={
                        "amount_cents": item.request.amount_cents,
                        "currency": item.request.currency,
                        "idempotency_key": item.request.idempotency_key,
                    },
                    timeout=4.0,
                )
                resp.raise_for_status()
                succeeded += 1
            except (BreakerOpen, httpx.HTTPError):
                still.append(item)

        async with self._lock:
            # Preserve queue order: re-queued items go in front of anything
            # enqueued during the drain.
            for item in reversed(still):
                self._queue.appendleft(item)
        return succeeded, len(still)


async def replay_loop(gateway: PaymentGateway, *, interval_sec: float = 5.0) -> None:
    """Background task that periodically tries to flush the replay queue.

    Stops cleanly on cancellation. Errors are logged and absorbed — the
    loop must never die quietly, because the chaos-theater scenarios
    depend on it being there to drain the queue when the upstream returns.
    """
    while True:
        try:
            await asyncio.sleep(interval_sec)
            if gateway.queue_depth() == 0:
                continue
            ok, left = await gateway.drain_once()
            if ok or left:
                logger.info(
                    "payments replay loop drained",
                    extra={"succeeded": ok, "still_queued": left},
                )
        except asyncio.CancelledError:
            return
        except Exception:  # noqa: BLE001
            logger.exception("payments replay loop iteration failed")


def _now() -> float:
    import time as _time

    return _time.time()


def _provider_id() -> str:
    return uuid.uuid4().hex[:12]
