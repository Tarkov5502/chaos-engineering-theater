"""Pydantic models — API request/response shapes.

Kept in one module on purpose: small surface, easier to audit than several
single-class files.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    display_name: str | None = Field(default=None, max_length=120)


class UserPublic(BaseModel):
    id: uuid.UUID
    email: EmailStr
    display_name: str | None
    created_at: datetime
    disabled: bool = False


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    access_expires_in_sec: int
    refresh_expires_in_sec: int


class RefreshRequest(BaseModel):
    refresh_token: str


class RotateKeysResponse(BaseModel):
    previous_kid: str | None
    new_kid: str
    pruned_kids: list[str]
