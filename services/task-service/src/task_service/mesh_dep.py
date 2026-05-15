"""Mesh-signature verification — applied as a dependency on every internal route.

The gateway signs requests with `X-Platform-Mesh-Identity / Signature /
Timestamp`. Downstream services verify those headers, parse out the
identity, and trust it for the duration of the request.

Public health probes / metrics bypass this guard — they're meant for
kubelet and Prometheus, neither of which carries gateway credentials.
"""
from __future__ import annotations

import uuid
from base64 import urlsafe_b64decode
from dataclasses import dataclass

from fastapi import Request

from platform_common.auth.mesh import MeshIdentity, MeshSignatureInvalid, verify
from platform_common.problem import from_request


@dataclass
class CallerContext:
    user_id: uuid.UUID
    scope: tuple[str, ...]


def _b64(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return urlsafe_b64decode(s + pad)


def _secrets(settings) -> list[bytes]:  # type: ignore[no-untyped-def]
    secrets: list[bytes] = [_b64(settings.mesh_secret_b64)]
    if settings.mesh_secret_previous_b64:
        secrets.append(_b64(settings.mesh_secret_previous_b64))
    return secrets


async def require_mesh(request: Request) -> CallerContext:
    """Use as `caller: CallerContext = Depends(require_mesh)`."""
    settings = request.app.state.platform.settings
    try:
        identity: MeshIdentity = verify(
            dict(request.headers),
            _secrets(settings),
            replay_window_sec=settings.mesh_replay_window_sec,
        )
    except MeshSignatureInvalid as e:
        # Raise nothing; FastAPI dep errors should turn into Problem Details.
        # We do it the explicit way via HTTPException-equivalent below.
        raise _MeshHalt(
            from_request(
                request,
                status=401,
                title="Mesh signature invalid",
                detail=str(e),
                type_uri="https://platform.example.com/problems/mesh-invalid",
            )
        )
    try:
        sub_uuid = uuid.UUID(identity.sub)
    except ValueError:
        raise _MeshHalt(
            from_request(request, status=400, title="invalid sub")
        )
    return CallerContext(user_id=sub_uuid, scope=identity.scope)


class _MeshHalt(Exception):
    def __init__(self, response):  # type: ignore[no-untyped-def]
        self.response = response
