"""HMAC-signed inter-service identity headers.

Once a request crosses the gateway, the user-facing JWT is dropped and the
identity flows internally via two headers signed by a shared HMAC secret:

  X-Platform-Mesh-Identity   <base64url(json{sub, scope, kid, request_id})>
  X-Platform-Mesh-Signature  v1=<hex(hmac_sha256(secret, timestamp + "." + identity))>
  X-Platform-Mesh-Timestamp  <unix int seconds>

The signature covers `timestamp + "." + identity_b64` so an attacker can't
replay an old signed identity blob — the verifier rejects timestamps that
are more than `replay_window_sec` away from its own clock.

The shared secret is loaded from Key Vault by the gateway and the downstream
services. Rotation is handled by allowing two simultaneous secrets during
a rotation window (same trust-window pattern as the JWT keyring), and the
verifier accepts any signature that validates with either.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from typing import Final

HEADER_IDENTITY: Final[str] = "X-Platform-Mesh-Identity"
HEADER_SIGNATURE: Final[str] = "X-Platform-Mesh-Signature"
HEADER_TIMESTAMP: Final[str] = "X-Platform-Mesh-Timestamp"

SIGNATURE_VERSION: Final[str] = "v1"


@dataclass(frozen=True)
class MeshIdentity:
    """The identity flowing on internal calls."""

    sub: str
    scope: tuple[str, ...]
    kid: str  # the kid of the originating JWT — useful for audit trails
    request_id: str

    def to_json(self) -> str:
        return json.dumps(
            {
                "sub": self.sub,
                "scope": list(self.scope),
                "kid": self.kid,
                "request_id": self.request_id,
            },
            separators=(",", ":"),
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, raw: str) -> MeshIdentity:
        obj = json.loads(raw)
        return cls(
            sub=str(obj["sub"]),
            scope=tuple(obj.get("scope", ())),
            kid=str(obj["kid"]),
            request_id=str(obj["request_id"]),
        )


class MeshSignatureInvalid(Exception):
    """The mesh signature failed to verify."""


def _b64url(b: bytes) -> str:
    return urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64url_decode(s: str) -> bytes:
    padding = "=" * (-len(s) % 4)
    return urlsafe_b64decode(s + padding)


def sign(identity: MeshIdentity, secret: bytes, *, now: int | None = None) -> dict[str, str]:
    """Produce the three headers needed to make a mesh-signed call.

    Returns a dict suitable for passing as kwargs to httpx.
    """
    now = now if now is not None else int(time.time())
    identity_b64 = _b64url(identity.to_json().encode())
    canonical = f"{now}.{identity_b64}".encode()
    digest = hmac.new(secret, canonical, hashlib.sha256).hexdigest()
    return {
        HEADER_IDENTITY: identity_b64,
        HEADER_SIGNATURE: f"{SIGNATURE_VERSION}={digest}",
        HEADER_TIMESTAMP: str(now),
    }


def verify(
    headers: dict[str, str],
    secrets: list[bytes],
    *,
    replay_window_sec: int = 60,
    now: int | None = None,
) -> MeshIdentity:
    """Verify the headers and return the parsed identity.

    `secrets` is a list to support seamless rotation — pass `[current,
    previous]` during the rotation window. Each is tried in order; the
    first match wins.
    """
    now = now if now is not None else int(time.time())

    # Look up case-insensitively. Starlette/FastAPI lowercase header names
    # already, but the abstraction works equally if someone hands us a
    # plain requests-style headers dict.
    lower = {k.lower(): v for k, v in headers.items()}
    identity_b64 = lower.get(HEADER_IDENTITY.lower())
    sig = lower.get(HEADER_SIGNATURE.lower())
    ts_raw = lower.get(HEADER_TIMESTAMP.lower())
    if not identity_b64 or not sig or not ts_raw:
        raise MeshSignatureInvalid("missing mesh headers")

    try:
        ts = int(ts_raw)
    except ValueError as e:
        raise MeshSignatureInvalid("bad timestamp") from e
    if abs(now - ts) > replay_window_sec:
        raise MeshSignatureInvalid("timestamp outside replay window")

    if not sig.startswith(f"{SIGNATURE_VERSION}="):
        raise MeshSignatureInvalid("unsupported signature version")
    digest_given = sig[len(SIGNATURE_VERSION) + 1 :]

    canonical = f"{ts}.{identity_b64}".encode()
    for secret in secrets:
        expected = hmac.new(secret, canonical, hashlib.sha256).hexdigest()
        # compare_digest defends against timing oracles even though we're
        # comparing hex strings — habit worth keeping.
        if hmac.compare_digest(expected, digest_given):
            return MeshIdentity.from_json(_b64url_decode(identity_b64).decode())

    raise MeshSignatureInvalid("signature mismatch")
