"""Liveness + readiness probes."""
from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request) -> dict[str, str]:
    """Readiness fails until the keyring is loaded — the service has nothing
    useful to do without it."""
    state = request.app.state.platform
    if state.ring.current_kid:
        return {"status": "ok", "kid": state.ring.current_kid}
    return {"status": "starting"}
