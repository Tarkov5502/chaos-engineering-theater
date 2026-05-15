"""Keyring bootstrap and rotation.

This module owns the actual key material in-process. The keyring lives in
memory, but the canonical store is Azure Key Vault in production: we
load on startup and write back on rotate. For tests / local dev we just
generate a fresh keyring at boot.

Design choice: the Key Vault integration is intentionally pluggable via a
`KeyMaterialStore` Protocol so that the unit tests never touch real Azure.
"""
from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from platform_common.auth.keyring import KeyEntry, KeyRing


@dataclass(frozen=True)
class StoredKey:
    kid: str
    private_pem: str
    public_pem: str
    created_at_unix: float


class KeyMaterialStore(Protocol):
    async def load(self) -> list[StoredKey]: ...
    async def append(self, key: StoredKey) -> None: ...
    async def prune(self, kids: Iterable[str]) -> None: ...


class InMemoryKeyMaterialStore:
    """For tests + local dev. Forgotten on process restart, which is fine
    because dev users re-login every time."""

    def __init__(self) -> None:
        self._keys: list[StoredKey] = []

    async def load(self) -> list[StoredKey]:
        return list(self._keys)

    async def append(self, key: StoredKey) -> None:
        self._keys.append(key)

    async def prune(self, kids: Iterable[str]) -> None:
        kid_set = set(kids)
        self._keys = [k for k in self._keys if k.kid not in kid_set]


def _gen_rsa_pair() -> tuple[str, str]:
    """Return (private_pem, public_pem). 2048-bit RSA is the modern minimum
    for new RS256 signing keys."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    pub = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return priv, pub


def _next_kid(existing: list[str]) -> str:
    """kid = `v<n>`. Pick the next integer above the current max."""
    n = 0
    for k in existing:
        if k.startswith("v"):
            try:
                n = max(n, int(k[1:]))
            except ValueError:
                continue
    return f"v{n + 1}"


async def bootstrap(store: KeyMaterialStore, *, trust_window_sec: int) -> KeyRing:
    """Load (or create) the keyring on startup."""
    ring = KeyRing(trust_window_sec=trust_window_sec)
    stored = await store.load()
    if stored:
        # Sort by creation; the newest becomes current.
        stored.sort(key=lambda k: k.created_at_unix)
        for k in stored:
            ring.install(
                KeyEntry(
                    kid=k.kid,
                    public_pem=k.public_pem,
                    private_pem=k.private_pem,
                    created_at_unix=k.created_at_unix,
                ),
                make_current=False,
            )
        # Re-install the newest as current.
        latest = stored[-1]
        ring.install(
            KeyEntry(
                kid=latest.kid,
                public_pem=latest.public_pem,
                private_pem=latest.private_pem,
                created_at_unix=latest.created_at_unix,
            ),
            make_current=True,
        )
        return ring

    # First boot — issue an initial key.
    priv, pub = _gen_rsa_pair()
    entry = StoredKey(kid="v1", private_pem=priv, public_pem=pub, created_at_unix=time.time())
    await store.append(entry)
    ring.install(
        KeyEntry(
            kid=entry.kid,
            public_pem=entry.public_pem,
            private_pem=entry.private_pem,
            created_at_unix=entry.created_at_unix,
        ),
        make_current=True,
    )
    return ring


async def rotate(ring: KeyRing, store: KeyMaterialStore) -> tuple[str | None, str, list[str]]:
    """Mint a new key, make it current, persist, prune anything past the
    trust window. Returns (previous_kid, new_kid, pruned_kids)."""
    previous = ring.current_kid
    priv, pub = _gen_rsa_pair()
    new_kid = _next_kid(ring.kids())
    now = time.time()
    new_entry = StoredKey(kid=new_kid, private_pem=priv, public_pem=pub, created_at_unix=now)
    await store.append(new_entry)
    ring.rotate(
        KeyEntry(
            kid=new_entry.kid,
            public_pem=new_entry.public_pem,
            private_pem=new_entry.private_pem,
            created_at_unix=new_entry.created_at_unix,
        )
    )
    pruned = ring.prune_expired()
    if pruned:
        await store.prune(pruned)
    return previous, new_kid, pruned
