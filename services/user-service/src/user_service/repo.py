"""Persistence layer — user repository.

Two interchangeable implementations behind one Protocol:
  * `InMemoryUserRepo` — for tests, local dev, and the chaos-theater demo
    where no Postgres is wired up.
  * `PostgresUserRepo` — real backing for production.

Both speak the same async interface so the service code never branches on
which one is active.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

_hasher = PasswordHasher()  # default argon2id parameters; safe modern defaults


@dataclass
class UserRecord:
    id: uuid.UUID
    email: str
    password_hash: str
    display_name: str | None
    created_at: datetime
    disabled: bool = False


class UserExists(Exception):
    """Raised when creating a user whose email is already taken."""


class UserNotFound(Exception):
    """Raised when a lookup misses or password verification fails.

    The single exception type for the two cases is deliberate: leaking
    "wrong password vs. no such user" via different error codes is a
    classic enumeration vector.
    """


class UserRepo(Protocol):
    async def create(
        self, *, email: str, password: str, display_name: str | None
    ) -> UserRecord: ...
    async def verify(self, *, email: str, password: str) -> UserRecord: ...
    async def get(self, user_id: uuid.UUID) -> UserRecord: ...


def hash_password(plaintext: str) -> str:
    return _hasher.hash(plaintext)


def check_password(hashed: str, plaintext: str) -> bool:
    try:
        return _hasher.verify(hashed, plaintext)
    except VerifyMismatchError:
        return False


class InMemoryUserRepo:
    """Process-local store. Not thread-safe across event loops; fine inside
    a single FastAPI instance."""

    def __init__(self) -> None:
        self._by_id: dict[uuid.UUID, UserRecord] = {}
        self._by_email: dict[str, uuid.UUID] = {}

    async def create(
        self, *, email: str, password: str, display_name: str | None
    ) -> UserRecord:
        key = email.lower()
        if key in self._by_email:
            raise UserExists(email)
        record = UserRecord(
            id=uuid.uuid4(),
            email=key,
            password_hash=hash_password(password),
            display_name=display_name,
            created_at=datetime.now(timezone.utc),
        )
        self._by_id[record.id] = record
        self._by_email[key] = record.id
        return record

    async def verify(self, *, email: str, password: str) -> UserRecord:
        key = email.lower()
        user_id = self._by_email.get(key)
        if user_id is None:
            # Still spend the time hashing so timing doesn't leak whether
            # the email was real. argon2 is slow enough that the difference
            # would otherwise be measurable.
            _hasher.hash(password)
            raise UserNotFound(email)
        record = self._by_id[user_id]
        if record.disabled or not check_password(record.password_hash, password):
            raise UserNotFound(email)
        return record

    async def get(self, user_id: uuid.UUID) -> UserRecord:
        record = self._by_id.get(user_id)
        if record is None:
            raise UserNotFound(str(user_id))
        return record


@dataclass
class PostgresUserRepo:
    """Real repo backed by asyncpg. Schema is created via the migration
    bundled at `migrations/0001_users.sql`."""

    pool: object  # asyncpg.Pool — typed loosely so the import stays optional
    _schema_loaded: bool = field(default=False, init=False)

    async def create(
        self, *, email: str, password: str, display_name: str | None
    ) -> UserRecord:
        key = email.lower()
        pw = hash_password(password)
        async with self.pool.acquire() as conn:  # type: ignore[attr-defined]
            row = await conn.fetchrow(
                """
                INSERT INTO users (id, email, password_hash, display_name, created_at, disabled)
                VALUES ($1, $2, $3, $4, NOW(), FALSE)
                ON CONFLICT (email) DO NOTHING
                RETURNING id, email, password_hash, display_name, created_at, disabled
                """,
                uuid.uuid4(),
                key,
                pw,
                display_name,
            )
        if row is None:
            raise UserExists(email)
        return UserRecord(**dict(row))

    async def verify(self, *, email: str, password: str) -> UserRecord:
        key = email.lower()
        async with self.pool.acquire() as conn:  # type: ignore[attr-defined]
            row = await conn.fetchrow(
                "SELECT id, email, password_hash, display_name, created_at, disabled FROM users WHERE email = $1",
                key,
            )
        if row is None:
            _hasher.hash(password)
            raise UserNotFound(email)
        record = UserRecord(**dict(row))
        if record.disabled or not check_password(record.password_hash, password):
            raise UserNotFound(email)
        return record

    async def get(self, user_id: uuid.UUID) -> UserRecord:
        async with self.pool.acquire() as conn:  # type: ignore[attr-defined]
            row = await conn.fetchrow(
                "SELECT id, email, password_hash, display_name, created_at, disabled FROM users WHERE id = $1",
                user_id,
            )
        if row is None:
            raise UserNotFound(str(user_id))
        return UserRecord(**dict(row))
