"""In-memory + Postgres task repository.

Same Protocol-based shape as user-service so the wiring code can stay
implementation-agnostic.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol

from .models import TaskStatus


@dataclass
class TaskRecord:
    id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    description: str | None
    status: TaskStatus
    created_at: datetime
    updated_at: datetime


class TaskNotFound(Exception):
    pass


class NotOwner(Exception):
    """Caller is authenticated but doesn't own the requested task."""


class TaskRepo(Protocol):
    async def create(self, *, owner_id: uuid.UUID, title: str, description: str | None) -> TaskRecord: ...
    async def list(self, *, owner_id: uuid.UUID) -> list[TaskRecord]: ...
    async def get(self, *, task_id: uuid.UUID, owner_id: uuid.UUID) -> TaskRecord: ...
    async def update(
        self,
        *,
        task_id: uuid.UUID,
        owner_id: uuid.UUID,
        title: str | None,
        description: str | None,
        status: TaskStatus | None,
    ) -> TaskRecord: ...
    async def delete(self, *, task_id: uuid.UUID, owner_id: uuid.UUID) -> None: ...


@dataclass
class InMemoryTaskRepo:
    _by_id: dict[uuid.UUID, TaskRecord] = field(default_factory=dict)

    async def create(self, *, owner_id, title, description):  # type: ignore[no-untyped-def]
        now = datetime.now(timezone.utc)
        record = TaskRecord(
            id=uuid.uuid4(),
            owner_id=owner_id,
            title=title,
            description=description,
            status=TaskStatus.OPEN,
            created_at=now,
            updated_at=now,
        )
        self._by_id[record.id] = record
        return record

    async def list(self, *, owner_id):  # type: ignore[no-untyped-def]
        return [t for t in self._by_id.values() if t.owner_id == owner_id]

    async def get(self, *, task_id, owner_id):  # type: ignore[no-untyped-def]
        record = self._by_id.get(task_id)
        if record is None:
            raise TaskNotFound(str(task_id))
        if record.owner_id != owner_id:
            raise NotOwner(str(task_id))
        return record

    async def update(self, *, task_id, owner_id, title, description, status):  # type: ignore[no-untyped-def]
        record = await self.get(task_id=task_id, owner_id=owner_id)
        if title is not None:
            record.title = title
        if description is not None:
            record.description = description
        if status is not None:
            record.status = status
        record.updated_at = datetime.now(timezone.utc)
        return record

    async def delete(self, *, task_id, owner_id):  # type: ignore[no-untyped-def]
        await self.get(task_id=task_id, owner_id=owner_id)
        self._by_id.pop(task_id, None)
