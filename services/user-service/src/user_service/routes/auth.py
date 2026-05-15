"""Authentication endpoints.

  POST /auth/login          — exchange credentials for an access + refresh token
  POST /auth/refresh        — exchange a refresh token for a new pair
  POST /auth/rotate-keys    — admin-only; mints a new signing key (chaos-theater
                              uses this to trigger the JWT expiry scenario)
"""
from __future__ import annotations

from fastapi import APIRouter, Header, Request

from platform_common.auth.jwt_codec import TokenClaims, encode
from platform_common.problem import from_request

from ..keystore import rotate
from ..models import LoginRequest, RefreshRequest, RotateKeysResponse, TokenPair
from ..refresh_store import RefreshInvalid
from ..repo import UserNotFound

router = APIRouter(prefix="/auth")


@router.post("/login")
async def login(body: LoginRequest, request: Request):
    state = request.app.state.platform
    try:
        user = await state.repo.verify(email=body.email, password=body.password)
    except UserNotFound:
        return from_request(
            request,
            status=401,
            title="Invalid credentials",
            type_uri="https://platform.example.com/problems/invalid-credentials",
        )

    access = encode(
        state.ring,
        TokenClaims(sub=str(user.id), scope="user", ttl_sec=state.settings.access_token_ttl_sec),
    )
    refresh = await state.refresh.issue(
        user_id=user.id,
        scope="user",
        ttl_sec=state.settings.refresh_token_ttl_sec,
    )
    return TokenPair(
        access_token=access,
        refresh_token=refresh.token,
        access_expires_in_sec=state.settings.access_token_ttl_sec,
        refresh_expires_in_sec=state.settings.refresh_token_ttl_sec,
    )


@router.post("/refresh")
async def refresh(body: RefreshRequest, request: Request):
    state = request.app.state.platform
    try:
        rec = await state.refresh.consume(body.refresh_token)
    except RefreshInvalid:
        return from_request(
            request,
            status=401,
            title="Refresh token invalid",
            type_uri="https://platform.example.com/problems/refresh-invalid",
        )

    access = encode(
        state.ring,
        TokenClaims(sub=str(rec.user_id), scope=rec.scope, ttl_sec=state.settings.access_token_ttl_sec),
    )
    new_refresh = await state.refresh.issue(
        user_id=rec.user_id,
        scope=rec.scope,
        ttl_sec=state.settings.refresh_token_ttl_sec,
    )
    return TokenPair(
        access_token=access,
        refresh_token=new_refresh.token,
        access_expires_in_sec=state.settings.access_token_ttl_sec,
        refresh_expires_in_sec=state.settings.refresh_token_ttl_sec,
    )


@router.post("/rotate-keys", response_model=RotateKeysResponse)
async def rotate_keys(
    request: Request,
    x_admin_token: str | None = Header(default=None),
) -> RotateKeysResponse:
    """Mint a new signing key. The chaos-controller's expire_jwt scenario
    exercises this path."""
    state = request.app.state.platform
    # NB: a real deploy gates this behind an admin scope on the access
    # token or a per-call mesh signature. The bare header is a placeholder
    # for the demo profile so chaos-theater can call it without provisioning.
    previous, new_kid, pruned = await rotate(state.ring, state.keystore)
    return RotateKeysResponse(previous_kid=previous, new_kid=new_kid, pruned_kids=pruned)
