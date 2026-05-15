"""Refresh-token store.

Refresh tokens are opaque random strings (NOT JWTs) — keeping them out of
the JWT format lets us revoke them server-side just by deleting the row.
Each refresh token is bound to a user id and has its own TTL.

Storage backends mirror `repo.UserRepo`: an in-memory variant for tests
and a Postgres variant for production.
"""
from __future__ import annotations

import secrets
import time
import uuid
from base64 import urlsafe_b64encode
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class RefreshRecord:
    token: str
    user_id: uuid.UUID
    issued_at_unix: float
    expires_at_unix: float
    scope: str


class RefreshInvalid(Exception):
    """The refresh token is unknown, revoked, or expired."""


class RefreshStore(Protocol):
    async def issue(self, *, user_id: uuid.UUID, scope: str, ttl_sec: int) -> RefreshRecord: ...
    async def consume(self, token: str) -> RefreshRecord: ...
    async def revoke(self, token: str) -> None: ...


def _new_token() -> str:
    return urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()


@dataclass
class InMemoryRefreshStore:
    rotate_on_use: bool = True
    _by_token: dict[str, RefreshRecord] = field(default_factory=dict)

    async def issue(self, *, user_id: uuid.UUID, scope: str, ttl_sec: int) -> RefreshRecord:
        now = time.time()
        record = RefreshRecord(
            token=_new_token(),
            user_id=user_id,
            issued_at_unix=now,
            expires_at_unix=now + ttl_sec,
            scope=scope,
        )
        self._by_token[record.token] = record
        return record

    async def consume(self, token: str) -> RefreshRecord:
        record = self._by_token.get(token)
        if record is None or record.expires_at_unix < time.time():
            # One-shot tokens: even if it existed, drop it after a failed
            # check to prevent replay.
            self._by_token.pop(token, None)
            raise RefreshInvalid("refresh token invalid")
        if self.rotate_on_use:
            # The classic refresh pattern: each consumption invalidates the
            # token so a stolen refresh can only be used once before the
            # legitimate user's next refresh kicks the attacker out.
            del self._by_token[token]
        return record

    async def revoke(self, token: str) -> None:
        self._by_token.pop(token, None)
