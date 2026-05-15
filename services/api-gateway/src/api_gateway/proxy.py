"""The actual proxy.

Each incoming request:
  1. Body-size check (return 413 if over the cap)
  2. Public-prefix shortcut → proxy through, no auth, no rate limit applied
  3. Rate-limit check (per-client-IP or per-sub)
  4. JWT verify (if route is protected)
  5. Build mesh-signed identity headers
  6. Acquire upstream bulkhead slot
  7. Call through the circuit breaker
  8. Stream the upstream response back to the client

Errors at each step are turned into Problem Details responses with the
right status code so the chaos-theater can render them in its timeline
distinctly (401 vs 429 vs 503 vs 504).
"""
from __future__ import annotations

import logging
from base64 import urlsafe_b64decode

import httpx
from fastapi import Request
from fastapi.responses import Response, StreamingResponse

from platform_common.auth.jwt_codec import TokenInvalid, decode
from platform_common.auth.mesh import MeshIdentity, sign
from platform_common.http.breaker import BreakerOpen
from platform_common.http.bulkhead import BulkheadFull
from platform_common.observability.correlation import current
from platform_common.observability.traceparent import (
    HEADER as TRACE_HEADER,
    child as child_trace,
    current as current_trace,
    encode as encode_trace,
)
from platform_common.problem import from_request

from .settings import Settings, UpstreamConfig, is_public_path, pick_upstream

logger = logging.getLogger(__name__)

# Hop-by-hop headers that must NOT be forwarded (RFC 7230 §6.1). Including
# `host` is intentional — httpx sets it itself based on the target URL.
HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
    }
)


def _mesh_secret(b64: str) -> bytes:
    pad = "=" * (-len(b64) % 4)
    return urlsafe_b64decode(b64 + pad)


async def proxy(request: Request) -> Response:
    state = request.app.state.platform
    settings: Settings = state.settings

    # ── 1. Body-size guard ──────────────────────────────────────────────
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > settings.body_size_limit_bytes:
        return from_request(
            request,
            status=413,
            title="Payload too large",
            type_uri="https://platform.example.com/problems/payload-too-large",
        )

    # ── 2. Routing ──────────────────────────────────────────────────────
    pick = pick_upstream(settings, request.url.path)
    if pick is None:
        return from_request(request, status=404, title="No route")
    upstream: UpstreamConfig = pick.config

    public = is_public_path(settings, request.url.path) or not upstream.requires_auth

    # ── 3. Rate limit (skipped for the SSE /stream — never-ending) ──────
    if request.url.path != "/stream":
        identity_key = request.client.host if request.client else "anon"
        decision = await state.rate_limiter.check(identity_key)
        if not decision.allowed:
            extras = {
                "retry_after_sec": decision.retry_after_sec,
                "reset_at_unix": decision.reset_at_unix,
                "backend": decision.backend,
            }
            r = from_request(
                request,
                status=429,
                title="Rate limit exceeded",
                type_uri="https://platform.example.com/problems/rate-limited",
                extras=extras,
            )
            r.headers["Retry-After"] = str(max(1, int(decision.retry_after_sec)))
            return r

    # ── 4. Auth ─────────────────────────────────────────────────────────
    decoded = None
    if not public:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            return from_request(
                request,
                status=401,
                title="Missing Bearer token",
                type_uri="https://platform.example.com/problems/missing-token",
            )
        try:
            decoded = decode(state.ring, auth.split(" ", 1)[1].strip())
        except TokenInvalid as e:
            return from_request(
                request,
                status=401,
                title="Token invalid",
                detail=str(e),
                type_uri="https://platform.example.com/problems/token-invalid",
            )

    # ── 5. Mesh signing ─────────────────────────────────────────────────
    forward_headers: dict[str, str] = {
        k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP
    }
    # Propagate the trace context as a fresh child span on the outbound call
    # so the downstream service's spans link back to this request.
    incoming_trace = current_trace()
    if incoming_trace is not None:
        forward_headers[TRACE_HEADER] = encode_trace(child_trace(incoming_trace))
    if decoded is not None:
        mesh = MeshIdentity(
            sub=decoded.sub,
            scope=decoded.scope,
            kid=decoded.kid,
            request_id=current() or "",
        )
        forward_headers.update(sign(mesh, state.mesh_secret))

    # ── 6 + 7. Bulkhead + breaker around the actual call ────────────────
    guards = state.guards.get(upstream.name)
    if guards is None:
        return from_request(request, status=503, title=f"upstream {upstream.name} not initialised")

    body = await request.body()
    target = f"{upstream.target.rstrip('/')}{request.url.path}"
    if request.url.query:
        target = f"{target}?{request.url.query}"

    async def _do_call() -> httpx.Response:
        return await state.http.request(
            request.method,
            target,
            headers=forward_headers,
            content=body if body else None,
            timeout=upstream.timeout_sec,
        )

    try:
        async with guards.bulkhead.slot():
            upstream_response = await guards.breaker.call_through(_do_call)
    except BulkheadFull:
        return from_request(
            request,
            status=503,
            title=f"upstream {upstream.name} saturated",
            type_uri="https://platform.example.com/problems/upstream-saturated",
        )
    except BreakerOpen:
        return from_request(
            request,
            status=503,
            title=f"upstream {upstream.name} breaker open",
            type_uri="https://platform.example.com/problems/upstream-breaker-open",
        )
    except httpx.TimeoutException:
        return from_request(
            request,
            status=504,
            title=f"upstream {upstream.name} timed out",
            type_uri="https://platform.example.com/problems/upstream-timeout",
        )
    except httpx.RequestError as e:
        return from_request(
            request,
            status=502,
            title=f"upstream {upstream.name} unreachable",
            detail=str(e),
            type_uri="https://platform.example.com/problems/upstream-unreachable",
        )

    # ── 8. Stream the response back ─────────────────────────────────────
    response_headers = {
        k: v for k, v in upstream_response.headers.items() if k.lower() not in HOP_BY_HOP
    }
    # SSE streams need to keep flowing; everything else is a plain body.
    if upstream_response.headers.get("content-type", "").startswith("text/event-stream"):
        return StreamingResponse(
            upstream_response.aiter_bytes(),
            status_code=upstream_response.status_code,
            headers=response_headers,
            media_type="text/event-stream",
        )
    return Response(
        content=upstream_response.content,
        status_code=upstream_response.status_code,
        headers=response_headers,
    )
