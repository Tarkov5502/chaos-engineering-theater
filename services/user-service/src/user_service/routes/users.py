"""User CRUD — minimal surface.

The chaos-controller cares that user-service exists and answers; it
doesn't drive any specific CRUD scenarios. So this is the small,
auditable surface that real customers would touch.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from platform_common.problem import from_request

from ..models import UserCreate, UserPublic
from ..repo import UserExists, UserNotFound

router = APIRouter(prefix="/users")


@router.post("", response_model=UserPublic, status_code=201)
async def create_user(body: UserCreate, request: Request):
    state = request.app.state.platform
    try:
        record = await state.repo.create(
            email=body.email, password=body.password, display_name=body.display_name
        )
    except UserExists:
        return from_request(
            request,
            status=409,
            title="Email already registered",
            type_uri="https://platform.example.com/problems/email-taken",
        )
    return UserPublic(
        id=record.id,
        email=record.email,
        display_name=record.display_name,
        created_at=record.created_at,
        disabled=record.disabled,
    )


@router.get("/{user_id}", response_model=UserPublic)
async def get_user(user_id: uuid.UUID, request: Request):
    state = request.app.state.platform
    try:
        record = await state.repo.get(user_id)
    except UserNotFound:
        return from_request(
            request,
            status=404,
            title="User not found",
        )
    return UserPublic(
        id=record.id,
        email=record.email,
        display_name=record.display_name,
        created_at=record.created_at,
        disabled=record.disabled,
    )
