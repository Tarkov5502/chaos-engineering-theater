"""Access-log middleware that emits one JSON line per request and records
Prometheus histogram + counter metrics.

Why our own and not uvicorn.access:
  * uvicorn's access log is plain-text, hostile to log aggregators
  * it doesn't know about our correlation id / trace id
  * we want one metric and one log per request, not two

This middleware is mounted last (i.e. the innermost layer) so it sees
the response after security headers, breakers, etc. have run.
"""
from __future__ import annotations

import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp

from ..observability.telemetry import http_request_counter, http_request_latency

logger = logging.getLogger("platform.access")


def _status_class(code: int) -> str:
    return f"{code // 100}xx"


class RequestLogMiddleware(BaseHTTPMiddleware):
    """Emit one log line + record one metric per request."""

    def __init__(self, app: ASGIApp, *, service: str) -> None:
        super().__init__(app)
        self.service = service
        # Lazily resolve so process metrics get the labels we want, and we
        # don't fight prometheus_client about duplicate registration.
        self._counter = http_request_counter()
        self._latency = http_request_latency()

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        start = time.perf_counter()
        route = request.url.path
        method = request.method
        try:
            response = await call_next(request)
            status = response.status_code
        except Exception:
            # Surface the metric for the error case before re-raising so
            # 5xx spikes show up even when handlers throw bare exceptions.
            self._counter.labels(self.service, route, method, "5xx").inc()
            elapsed = time.perf_counter() - start
            self._latency.labels(self.service, route, method).observe(elapsed)
            logger.exception(
                "request errored",
                extra={"route": route, "method": method, "elapsed_ms": int(elapsed * 1000)},
            )
            raise

        elapsed = time.perf_counter() - start
        self._counter.labels(self.service, route, method, _status_class(status)).inc()
        self._latency.labels(self.service, route, method).observe(elapsed)

        # Skip access-log noise for the high-volume health probes; metrics
        # still capture them so SREs aren't blind.
        if route not in ("/health/live", "/health/ready", "/metrics"):
            logger.info(
                "request",
                extra={
                    "route": route,
                    "method": method,
                    "status": status,
                    "elapsed_ms": int(elapsed * 1000),
                },
            )
        return response
