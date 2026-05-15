"""Pydantic shapes for task-service."""
from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    status: TaskStatus | None = None


class TaskPublic(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    description: str | None
    status: TaskStatus
    created_at: datetime
    updated_at: datetime


class ChargeRequest(BaseModel):
    amount_cents: int = Field(ge=1, le=10_000_000)
    idempotency_key: str = Field(min_length=8, max_length=128)
    currency: str = Field(default="USD", min_length=3, max_length=3)


class ChargeResult(BaseModel):
    status: str
    provider_id: str | None
    queued: bool = False
