"""Per-upstream guard objects: one circuit breaker + one bulkhead per name.

The chaos-controller narrates these explicitly:
  "circuit-breaker/api-gateway: state=OPEN"
  "api-gateway: bulkhead pool-task-service saturated (32/32)"
"""
from __future__ import annotations

from dataclasses import dataclass

from platform_common.http.breaker import CircuitBreaker
from platform_common.http.bulkhead import Bulkhead


@dataclass
class UpstreamGuards:
    breaker: CircuitBreaker
    bulkhead: Bulkhead


class GuardRegistry:
    """Holds one (breaker, bulkhead) per upstream name."""

    def __init__(self) -> None:
        self._by_name: dict[str, UpstreamGuards] = {}

    def get(self, name: str) -> UpstreamGuards | None:
        return self._by_name.get(name)

    def install(
        self,
        name: str,
        *,
        bulkhead_size: int,
        breaker_threshold: int,
        breaker_reset_sec: float,
    ) -> UpstreamGuards:
        # Re-install replaces the prior guard pair — useful when config
        # reloads tweak capacity.
        guards = UpstreamGuards(
            breaker=CircuitBreaker(
                target=name,
                failure_threshold=breaker_threshold,
                reset_after_sec=breaker_reset_sec,
            ),
            bulkhead=Bulkhead(f"pool-{name}", max_concurrent=bulkhead_size),
        )
        self._by_name[name] = guards
        return guards

    def names(self) -> list[str]:
        return list(self._by_name.keys())
