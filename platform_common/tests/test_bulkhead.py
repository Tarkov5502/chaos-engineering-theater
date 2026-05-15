"""Bulkhead tests — block vs reject saturation behaviour."""
from __future__ import annotations

import asyncio

import pytest

from platform_common.http.bulkhead import Bulkhead, BulkheadFull, SaturationPolicy


@pytest.mark.asyncio
async def test_allows_up_to_capacity() -> None:
    bh = Bulkhead("pool", max_concurrent=2)
    async def hold(delay: float) -> None:
        async with bh.slot():
            await asyncio.sleep(delay)
    await asyncio.gather(hold(0.01), hold(0.01))
    assert bh.in_flight == 0


@pytest.mark.asyncio
async def test_block_saturates_then_releases() -> None:
    bh = Bulkhead("pool", max_concurrent=1, policy=SaturationPolicy.BLOCK, acquire_timeout_sec=0.5)
    holder_started = asyncio.Event()
    release = asyncio.Event()

    async def holder() -> None:
        async with bh.slot():
            holder_started.set()
            await release.wait()

    async def waiter() -> str:
        async with bh.slot():
            return "got it"

    h = asyncio.create_task(holder())
    await holder_started.wait()
    w = asyncio.create_task(waiter())
    await asyncio.sleep(0.05)  # let waiter start blocking
    assert not w.done()
    release.set()
    result = await w
    await h
    assert result == "got it"


@pytest.mark.asyncio
async def test_block_times_out() -> None:
    bh = Bulkhead("pool", max_concurrent=1, policy=SaturationPolicy.BLOCK, acquire_timeout_sec=0.05)
    holder_started = asyncio.Event()

    async def holder() -> None:
        async with bh.slot():
            holder_started.set()
            await asyncio.sleep(0.3)

    h = asyncio.create_task(holder())
    await holder_started.wait()
    with pytest.raises(BulkheadFull):
        async with bh.slot():
            pass
    await h


@pytest.mark.asyncio
async def test_invalid_capacity() -> None:
    with pytest.raises(ValueError):
        Bulkhead("p", max_concurrent=0)
