"""JWT verification — applied as a FastAPI dependency on protected routes.

The chaos-theater's `expire_jwt` scenario walks this exact codepath:
  "api-gateway: 401 unauthorized — kid=k1 not in trust list"
"""
from __future__ import annotations

from fastapi import Request

from platform_common.auth.jwt_codec import DecodedToken, TokenInvalid, decode
from platform_common.problem import from_request


async def verify_bearer(request: Request) -> DecodedToken | None:
    """Return the decoded token if present and valid.

    On failure this returns a 401 Problem Details response via FastAPI's
    exception-like flow. The caller (proxy handler) checks for `None`-ish
    by inspecting the response type.
    """
    ring = request.app.state.platform.ring
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise _Halt(
            from_request(
                request,
                status=401,
                title="Missing Bearer token",
                type_uri="https://platform.example.com/problems/missing-token",
            )
        )
    token = auth.split(" ", 1)[1].strip()
    try:
        return decode(ring, token)
    except TokenInvalid as e:
        raise _Halt(
            from_request(
                request,
                status=401,
                title="Token invalid",
                detail=str(e),
                type_uri="https://platform.example.com/problems/token-invalid",
            )
        )


class _Halt(Exception):
    """Internal sentinel — carries the prepared Problem Details response so
    the proxy handler can short-circuit without raising HTTPException
    (which Pydantic would translate into a different body shape)."""

    def __init__(self, response):  # type: ignore[no-untyped-def]
        self.response = response
