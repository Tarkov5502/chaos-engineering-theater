"""Rate limiter tests, both Redis-backed and in-memory.

The Redis path is exercised against `fakeredis` so the test suite stays
hermetic. The fallback path is checked by hooking the underlying Redis
client to raise.
"""
from __future__ import annotations

import asyncio

import fakeredis.aioredis as fakeredis_async
import pytest

from platform_common.http.rate_limit import (
    Decision,
    InMemoryRateLimiter,
    SlidingWindowLimiter,
)


@pytest.fixture
async def redis_client():
    client = fakeredis_async.FakeRedis()
    yield client
    await client.aclose()


@pytest.mark.asyncio
async def test_in_memory_allows_until_limit() -> None:
    rl = InMemoryRateLimiter(limit=3, window_sec=10)
    results: list[Decision] = []
    for _ in range(4):
        results.append(await rl.check("u1"))
    assert [r.allowed for r in results] == [True, True, True, False]
    assert results[-1].retry_after_sec > 0


@pytest.mark.asyncio
async def test_in_memory_independent_identities() -> None:
    rl = InMemoryRateLimiter(limit=1, window_sec=10)
    assert (await rl.check("a")).allowed
    assert (await rl.check("b")).allowed
    assert not (await rl.check("a")).allowed


@pytest.mark.asyncio
async def test_in_memory_window_slides() -> None:
    rl = InMemoryRateLimiter(limit=1, window_sec=0.05)
    assert (await rl.check("u1")).allowed
    assert not (await rl.check("u1")).allowed
    await asyncio.sleep(0.07)
    assert (await rl.check("u1")).allowed


@pytest.mark.asyncio
async def test_redis_backed_happy_path(redis_client) -> None:
    rl = SlidingWindowLimiter(redis_client, limit=2, window_sec=5)
    d1 = await rl.check("u1")
    d2 = await rl.check("u1")
    d3 = await rl.check("u1")
    assert d1.allowed and d1.backend == "redis"
    assert d2.allowed and d2.backend == "redis"
    assert not d3.allowed


@pytest.mark.asyncio
async def test_falls_back_to_memory_on_redis_error() -> None:
    """When the Redis client raises, the limiter should serve from memory
    rather than failing closed."""

    class BrokenClient:
        def pipeline(self, transaction: bool = True):
            raise __import__("redis").exceptions.RedisError("offline")

    rl = SlidingWindowLimiter(BrokenClient(), limit=1, window_sec=5)  # type: ignore[arg-type]
    d1 = await rl.check("u1")
    d2 = await rl.check("u1")
    assert d1.allowed and d1.backend == "memory"
    assert not d2.allowed and d2.backend == "memory"
