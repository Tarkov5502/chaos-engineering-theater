"""Circuit breaker tests.

The chaos-controller narrates the state transitions explicitly:

  CLOSED → OPEN  on consecutive failures
  OPEN   → HALF_OPEN after reset_after_sec
  HALF_OPEN → CLOSED on successful probe
  HALF_OPEN → OPEN  on probe failure (clock resets)
"""
from __future__ import annotations

import time

import pytest

from platform_common.http.breaker import (
    BreakerOpen,
    BreakerState,
    BreakerStateChange,
    CircuitBreaker,
)


async def _ok() -> str:
    return "ok"


async def _fail() -> str:
    raise RuntimeError("boom")


@pytest.mark.asyncio
async def test_starts_closed() -> None:
    cb = CircuitBreaker("svc")
    assert cb.state is BreakerState.CLOSED


@pytest.mark.asyncio
async def test_closed_passes_calls_through() -> None:
    cb = CircuitBreaker("svc")
    result = await cb.call_through(_ok)
    assert result == "ok"


@pytest.mark.asyncio
async def test_opens_after_threshold_failures() -> None:
    cb = CircuitBreaker("svc", failure_threshold=3, reset_after_sec=60)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            await cb.call_through(_fail)
    assert cb.state is BreakerState.OPEN


@pytest.mark.asyncio
async def test_open_breaker_rejects_fast() -> None:
    cb = CircuitBreaker("svc", failure_threshold=1, reset_after_sec=60)
    with pytest.raises(RuntimeError):
        await cb.call_through(_fail)
    with pytest.raises(BreakerOpen):
        await cb.call_through(_ok)


@pytest.mark.asyncio
async def test_half_open_after_reset() -> None:
    cb = CircuitBreaker("svc", failure_threshold=1, reset_after_sec=0.01)
    with pytest.raises(RuntimeError):
        await cb.call_through(_fail)
    assert cb.state is BreakerState.OPEN
    time.sleep(0.05)
    # The transition to HALF_OPEN is lazy; reading state is not enough.
    # call_through() triggers the check.
    result = await cb.call_through(_ok)
    assert result == "ok"
    assert cb.state is BreakerState.CLOSED


@pytest.mark.asyncio
async def test_half_open_reopens_on_probe_failure() -> None:
    cb = CircuitBreaker("svc", failure_threshold=1, reset_after_sec=0.01)
    with pytest.raises(RuntimeError):
        await cb.call_through(_fail)
    time.sleep(0.05)
    with pytest.raises(RuntimeError):
        await cb.call_through(_fail)
    assert cb.state is BreakerState.OPEN


@pytest.mark.asyncio
async def test_consecutive_counter_resets_on_success() -> None:
    """A success in CLOSED should zero the failure streak so an intermittent
    error doesn't trip the breaker."""
    cb = CircuitBreaker("svc", failure_threshold=3, reset_after_sec=60)
    with pytest.raises(RuntimeError):
        await cb.call_through(_fail)
    with pytest.raises(RuntimeError):
        await cb.call_through(_fail)
    await cb.call_through(_ok)  # reset
    with pytest.raises(RuntimeError):
        await cb.call_through(_fail)
    assert cb.state is BreakerState.CLOSED


@pytest.mark.asyncio
async def test_state_change_callback_fires() -> None:
    events: list[BreakerStateChange] = []
    cb = CircuitBreaker(
        "svc",
        failure_threshold=1,
        reset_after_sec=60,
        on_change=events.append,
    )
    with pytest.raises(RuntimeError):
        await cb.call_through(_fail)
    assert events[-1].to_state is BreakerState.OPEN
