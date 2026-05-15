"""JWKS fetcher → builds and refreshes a local KeyRing of public keys.

The gateway pulls public keys from user-service. It never holds private
material. On a refresh failure we keep serving with the last known good
ring — that's what lets the gateway survive a user-service outage as far
as token verification is concerned. Token issuance still fails (no other
service signs tokens) but in-flight clients with valid tokens are unaffected.
"""
from __future__ import annotations

import asyncio
import logging
import time
from base64 import urlsafe_b64decode

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers

from platform_common.auth.keyring import KeyEntry, KeyRing

logger = logging.getLogger(__name__)


def _b64uint(s: str) -> int:
    pad = "=" * (-len(s) % 4)
    return int.from_bytes(urlsafe_b64decode(s + pad), "big")


def _jwk_to_pem(jwk: dict[str, str]) -> str:
    if jwk.get("kty") != "RSA":
        raise ValueError(f"unsupported kty {jwk.get('kty')!r}")
    n = _b64uint(jwk["n"])
    e = _b64uint(jwk["e"])
    pub = RSAPublicNumbers(e=e, n=n).public_key()
    return pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()


async def fetch_into_ring(client: httpx.AsyncClient, url: str, ring: KeyRing) -> int:
    """Pull the JWKS, replace the ring contents. Returns the number of keys loaded."""
    resp = await client.get(url, timeout=5.0)
    resp.raise_for_status()
    doc = resp.json()
    keys = doc.get("keys", [])
    if not keys:
        raise ValueError("jwks response had no keys")
    # We assume the latest kid (lexicographically max `v<n>`) is the current one.
    sorted_keys = sorted(keys, key=lambda k: _kid_sort_key(k.get("kid", "")))
    for jwk in sorted_keys:
        kid = jwk["kid"]
        pem = _jwk_to_pem(jwk)
        ring.install(
            KeyEntry(kid=kid, public_pem=pem, private_pem=None, created_at_unix=time.time()),
            make_current=(jwk is sorted_keys[-1]),
        )
    return len(sorted_keys)


def _kid_sort_key(kid: str) -> int:
    if kid.startswith("v"):
        try:
            return int(kid[1:])
        except ValueError:
            return -1
    return -1


class JwksRefresher:
    """Background task that refreshes the ring on a cadence."""

    def __init__(self, client: httpx.AsyncClient, url: str, ring: KeyRing, interval_sec: int) -> None:
        self._client = client
        self._url = url
        self._ring = ring
        self._interval = interval_sec
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        # First pull is synchronous so the gateway doesn't accept traffic
        # before it can verify a single token.
        try:
            n = await fetch_into_ring(self._client, self._url, self._ring)
            logger.info("jwks: loaded %d keys; current_kid=%s", n, self._ring.current_kid)
        except Exception:
            logger.exception("jwks: initial fetch failed — gateway will not accept auth'd traffic until next refresh")
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval)
                await fetch_into_ring(self._client, self._url, self._ring)
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.warning("jwks: refresh failed: %s — keeping last-known-good ring", e)
