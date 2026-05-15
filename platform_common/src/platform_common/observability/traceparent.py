"""W3C Trace Context propagation (RFC: https://www.w3.org/TR/trace-context/).

We don't ship a full OpenTelemetry SDK here — that's a heavier dependency
than we want in the shared library. What we DO ship is a minimal
implementation of the `traceparent` header so:

  * incoming traceparent headers are parsed and bound to a ContextVar
  * outbound httpx calls propagate the trace by emitting a fresh child
  * log lines automatically tag `trace_id` and `span_id`

Format: `traceparent: 00-<32-hex trace-id>-<16-hex span-id>-<2-hex flags>`

When the caller swaps in OTel later, the only thing that changes is the
ContextVar plumbing; the wire format is identical.
"""
from __future__ import annotations

import secrets
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Final

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

HEADER: Final[str] = "traceparent"
VERSION: Final[str] = "00"
FLAG_SAMPLED: Final[int] = 1


@dataclass(frozen=True)
class TraceContext:
    trace_id: str  # 32 hex chars
    span_id: str   # 16 hex chars
    flags: int     # 8-bit int, bit 0 = sampled


_ctx: ContextVar[TraceContext | None] = ContextVar("platform_traceparent", default=None)


def current() -> TraceContext | None:
    return _ctx.get()


def new_trace_context(*, sampled: bool = True) -> TraceContext:
    return TraceContext(
        trace_id=secrets.token_hex(16),
        span_id=secrets.token_hex(8),
        flags=FLAG_SAMPLED if sampled else 0,
    )


def parse(header_value: str) -> TraceContext | None:
    """Parse a `traceparent` header. Returns None on any malformed input —
    incoming traceparent values are caller-controlled, so we tolerate garbage."""
    parts = header_value.split("-")
    if len(parts) != 4:
        return None
    version, trace_id, span_id, flags = parts
    if version != VERSION:
        return None
    if len(trace_id) != 32 or len(span_id) != 16 or len(flags) != 2:
        return None
    if trace_id == "0" * 32 or span_id == "0" * 16:
        # Spec: these are invalid values.
        return None
    try:
        flag_int = int(flags, 16)
    except ValueError:
        return None
    return TraceContext(trace_id=trace_id, span_id=span_id, flags=flag_int)


def encode(ctx: TraceContext) -> str:
    return f"{VERSION}-{ctx.trace_id}-{ctx.span_id}-{ctx.flags:02x}"


def child(ctx: TraceContext) -> TraceContext:
    """Return a fresh span that shares the trace id — what an outbound call
    should propagate."""
    return TraceContext(trace_id=ctx.trace_id, span_id=secrets.token_hex(8), flags=ctx.flags)


class TraceparentMiddleware(BaseHTTPMiddleware):
    """Bind a TraceContext for the lifetime of every request.

    If the client provided a valid traceparent we adopt it (with a fresh
    span id of our own); otherwise we mint a new trace.
    """

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        incoming = request.headers.get(HEADER)
        parsed = parse(incoming) if incoming else None
        if parsed is None:
            ctx = new_trace_context()
        else:
            ctx = TraceContext(
                trace_id=parsed.trace_id,
                span_id=secrets.token_hex(8),
                flags=parsed.flags,
            )
        token = _ctx.set(ctx)
        try:
            response = await call_next(request)
        finally:
            _ctx.reset(token)
        response.headers[HEADER] = encode(ctx)
        return response
