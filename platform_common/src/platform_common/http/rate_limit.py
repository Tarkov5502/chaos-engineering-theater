"""Sliding-window rate limiter — Redis-backed with in-memory fallback.

Why sliding window and not token bucket:
  Sliding window gives more even traffic shaping than fixed windows
  (no burst at the boundary) and is simpler operationally than token
  bucket (no leak rate to tune). We track the timestamps of recent hits
  in a sorted set keyed by `{prefix}:{identity}`; before each decision we
  evict everything older than `window_sec`, then count what's left.

Why a fallback:
  Redis is the rate limiter's hot path. When Redis goes away — and the
  chaos-controller deliberately makes that happen — we don't want every
  request to fail closed. The fallback is per-replica in-memory: each
  gateway pod tracks its own bucket. That intentionally relaxes the global
  cap during an outage (you get N×limit across N pods) but keeps the
  service available. The chaos-theater explicitly narrates this trade.

Two `Decision` outcomes:
  ALLOWED — remaining count + reset hint included
  DENIED  — retry-after hint included
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections import deque
from dataclasses import dataclass
from typing import Protocol

import redis.asyncio as aioredis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    remaining: int
    retry_after_sec: float
    reset_at_unix: float
    backend: str  # "redis" or "memory" — useful for emitting a metric


class RateLimiter(Protocol):
    async def check(self, identity: str) -> Decision: ...


class SlidingWindowLimiter:
    """The real limiter. Talks to Redis; falls back to in-memory on errors.

    Each instance holds its own in-memory deque registry, so the fallback
    is per-process. That is intentional (see module docstring).
    """

    def __init__(
        self,
        redis: aioredis.Redis,
        *,
        limit: int,
        window_sec: float,
        key_prefix: str = "rl",
    ) -> None:
        self._redis = redis
        self._limit = limit
        self._window = window_sec
        self._prefix = key_prefix
        self._memory: dict[str, deque[float]] = {}
        self._memory_lock = asyncio.Lock()
        self._fallback_streak = 0  # how many consecutive Redis failures

    async def check(self, identity: str) -> Decision:
        key = f"{self._prefix}:{identity}"
        try:
            decision = await self._check_redis(key)
            if self._fallback_streak:
                logger.info("rate-limiter: redis recovered after %d failures", self._fallback_streak)
            self._fallback_streak = 0
            return decision
        except RedisError as e:
            self._fallback_streak += 1
            # Only log the first failure of a streak — avoids log spam during
            # a multi-second Redis outage.
            if self._fallback_streak == 1:
                logger.warning("rate-limiter: redis unavailable (%s) — falling back in-memory", e)
            return await self._check_memory(key)

    # ── Redis path ──────────────────────────────────────────────────────
    async def _check_redis(self, key: str) -> Decision:
        now = time.time()
        cutoff = now - self._window

        # Each hit needs a unique sorted-set member or ZADD will overwrite
        # the previous score for the same identity, causing the bucket to
        # never grow. A small random token is plenty — collisions are
        # astronomically unlikely and only matter within a single window.
        member = f"{now:.6f}:{secrets.token_hex(8)}"

        # Pipeline: trim old entries, add current, count, set TTL — atomic
        # ish (Redis runs commands in order on the connection, and the
        # pipeline returns aggregate results in one round trip).
        async with self._redis.pipeline(transaction=False) as pipe:
            pipe.zremrangebyscore(key, "-inf", cutoff)
            pipe.zadd(key, {member: now})
            pipe.zcount(key, cutoff, "+inf")
            pipe.expire(key, int(self._window) + 1)
            _, _, count, _ = await pipe.execute()

        if count > self._limit:
            # We added our own hit; remove it so a denied request doesn't
            # count against the next window. Slightly slower path, only
            # taken on denials.
            await self._redis.zrem(key, member)
            return Decision(
                allowed=False,
                remaining=0,
                retry_after_sec=self._window,
                reset_at_unix=now + self._window,
                backend="redis",
            )

        return Decision(
            allowed=True,
            remaining=max(0, self._limit - count),
            retry_after_sec=0.0,
            reset_at_unix=now + self._window,
            backend="redis",
        )

    # ── In-memory fallback ──────────────────────────────────────────────
    async def _check_memory(self, key: str) -> Decision:
        now = time.time()
        cutoff = now - self._window
        async with self._memory_lock:
            buf = self._memory.get(key)
            if buf is None:
                buf = deque()
                self._memory[key] = buf
            # Evict expired hits.
            while buf and buf[0] < cutoff:
                buf.popleft()
            if len(buf) >= self._limit:
                return Decision(
                    allowed=False,
                    remaining=0,
                    retry_after_sec=max(0.0, buf[0] + self._window - now),
                    reset_at_unix=buf[0] + self._window,
                    backend="memory",
                )
            buf.append(now)
            return Decision(
                allowed=True,
                remaining=self._limit - len(buf),
                retry_after_sec=0.0,
                reset_at_unix=now + self._window,
                backend="memory",
            )


class InMemoryRateLimiter:
    """Pure in-memory implementation, useful for tests and for services that
    legitimately don't need Redis (a single-replica admin tool, say)."""

    def __init__(self, *, limit: int, window_sec: float) -> None:
        self._limit = limit
        self._window = window_sec
        self._buckets: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()

    async def check(self, identity: str) -> Decision:
        now = time.time()
        cutoff = now - self._window
        async with self._lock:
            buf = self._buckets.setdefault(identity, deque())
            while buf and buf[0] < cutoff:
                buf.popleft()
            if len(buf) >= self._limit:
                return Decision(
                    allowed=False,
                    remaining=0,
                    retry_after_sec=max(0.0, buf[0] + self._window - now),
                    reset_at_unix=buf[0] + self._window,
                    backend="memory",
                )
            buf.append(now)
            return Decision(
                allowed=True,
                remaining=self._limit - len(buf),
                retry_after_sec=0.0,
                reset_at_unix=now + self._window,
                backend="memory",
            )
