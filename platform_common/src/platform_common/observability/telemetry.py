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


def http_request_counter(registry: CollectorRegistry | None = None) -> Counter:
    return Counter(
        "platform_http_requests_total",
        "HTTP requests received, by route and status class.",
        labelnames=("service", "route", "method", "status_class"),
        registry=registry or REGISTRY,
    )


def http_request_latency(registry: CollectorRegistry | None = None) -> Histogram:
    return Histogram(
        "platform_http_request_duration_seconds",
        "HTTP request handler latency.",
        labelnames=("service", "route", "method"),
        buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
        registry=registry or REGISTRY,
    )


def rate_limit_decisions(registry: CollectorRegistry | None = None) -> Counter:
    return Counter(
        "platform_rate_limit_decisions_total",
        "Rate-limiter decisions, by backend and outcome.",
        labelnames=("service", "backend", "outcome"),
        registry=registry or REGISTRY,
    )


def breaker_transitions(registry: CollectorRegistry | None = None) -> Counter:
    return Counter(
        "platform_breaker_transitions_total",
        "Circuit-breaker state transitions, by target and direction.",
        labelnames=("service", "target", "from_state", "to_state"),
        registry=registry or REGISTRY,
    )


async def _metrics_handler(_request: Request) -> Response:
    body = generate_latest(REGISTRY)
    return Response(content=body, media_type=CONTENT_TYPE_LATEST)


def mount(app: FastAPI, *, path: str = "/metrics") -> None:
    """Attach the /metrics endpoint to a FastAPI app."""
    app.add_route(path, _metrics_handler, methods=["GET"], include_in_schema=False)
