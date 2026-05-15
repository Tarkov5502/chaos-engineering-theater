"""Public JWKS endpoint — `GET /.well-known/jwks.json`.

The api-gateway fetches this on startup (and periodically refreshes it)
so it can verify access tokens without holding the private keys.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/.well-known/jwks.json")
async def jwks(request: Request) -> dict[str, object]:
    state = request.app.state.platform
    return state.ring.to_jwks()
