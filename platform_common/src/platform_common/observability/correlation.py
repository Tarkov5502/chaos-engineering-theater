"""Correlation-ID middleware + context.

The gateway accepts an incoming `X-Platform-Correlation-Id` (or assigns
one if absent) and propagates it on every outbound call. Downstream
services read the header off the request, set it on their logger
context, and pass it forward.

`current()` returns the active correlation id for the current task — used
by the structured logger formatter so every log line is automatically
tagged.
"""
from __future__ import annotations

import secrets
from base64 import urlsafe_b64encode
from contextvars import ContextVar
from typing import Final

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp

HEADER: Final[str] = "X-Platform-Correlation-Id"

_correlation_id: ContextVar[str | None] = ContextVar("platform_correlation_id", default=None)


def current() -> str | None:
    """The correlation id bound to the current async task, if any."""
    return _correlation_id.get()


def new_correlation_id() -> str:
    # 96 bits of randomness, URL-safe; small enough to fit in log lines.
    return urlsafe_b64encode(secrets.token_bytes(12)).rstrip(b"=").decode()


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Bind a correlation id to every request and echo it on the response.

    Accept whatever the client sends as long as it's a printable, bounded
    string — sanitisation matters because this value ends up in log lines
    and metrics labels.
    """

    MAX_LEN = 64

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        incoming = request.headers.get(HEADER, "")
        if not self._looks_safe(incoming):
            incoming = ""
        cid = incoming or new_correlation_id()
        token = _correlation_id.set(cid)
        try:
            response = await call_next(request)
        finally:
            _correlation_id.reset(token)
        response.headers[HEADER] = cid
        return response

    @classmethod
    def _looks_safe(cls, raw: str) -> bool:
        if not raw or len(raw) > cls.MAX_LEN:
            return False
        # Allow url-safe-b64 characters plus dashes and underscores —
        # broad enough to accept ULIDs, UUIDs, and arbitrary platform-prefixed
        # ids without being a wide-open header.
        return all(c.isalnum() or c in "-_." for c in raw)
