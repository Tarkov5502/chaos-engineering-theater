"""Prometheus metrics registry helpers.

Each service exposes `/metrics` via a FastAPI route added by `mount(app)`.
We keep the metric *definitions* in one place so the label cardinality is
consistent across services; per-service custom metrics can extend this
elsewhere.
"""
from __future__ import annotations

from fastapi import FastAPI
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from starlette.requests import Request
from starlette.responses import Response


def _get_or_create_counter(
    name: str, doc: str, labels: tuple[str, ...], registry: CollectorRegistry
) -> Counter:
    """Idempotent Counter factory.

    prometheus_client raises on duplicate registration, which would make
    test isolation impossible (each new app instance would try to register
    the same metric). We sidestep that by reusing the existing collector
    when its name is already present in the registry.
    """
    existing = getattr(registry, "_names_to_collectors", {}).get(name)
    if existing is not None:
        return existing  # type: ignore[return-value]
    return Counter(name, doc, labelnames=labels, registry=registry)


def _get_or_create_histogram(
    name: str,
    doc: str,
    labels: tuple[str, ...],
    buckets: tuple[float, ...],
    registry: CollectorRegistry,
) -> Histogram:
    existing = getattr(registry, "_names_to_collectors", {}).get(name)
    if existing is not None:
        return existing  # type: ignore[return-value]
    return Histogram(name, doc, labelnames=labels, buckets=buckets, registry=registry)


def http_request_counter(registry: CollectorRegistry | None = None) -> Counter:
    return _get_or_create_counter(
        "platform_http_requests_total",
        "HTTP requests received, by route and status class.",
        ("service", "route", "method", "status_class"),
        registry or REGISTRY,
    )


def http_request_latency(registry: CollectorRegistry | None = None) -> Histogram:
    return _get_or_create_histogram(
        "platform_http_request_duration_seconds",
        "HTTP request handler latency.",
        ("service", "route", "method"),
        (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
        registry or REGISTRY,
    )


def rate_limit_decisions(registry: CollectorRegistry | None = None) -> Counter:
    return _get_or_create_counter(
        "platform_rate_limit_decisions_total",
        "Rate-limiter decisions, by backend and outcome.",
        ("service", "backend", "outcome"),
        registry or REGISTRY,
    )


def breaker_transitions(registry: CollectorRegistry | None = None) -> Counter:
    return _get_or_create_counter(
        "platform_breaker_transitions_total",
        "Circuit-breaker state transitions, by target and direction.",
        ("service", "target", "from_state", "to_state"),
        registry or REGISTRY,
    )


async def _metrics_handler(_request: Request) -> Response:
    body = generate_latest(REGISTRY)
    return Response(content=body, media_type=CONTENT_TYPE_LATEST)


def mount(app: FastAPI, *, path: str = "/metrics") -> None:
    """Attach the /metrics endpoint to a FastAPI app."""
    app.add_route(path, _metrics_handler, methods=["GET"], include_in_schema=False)
