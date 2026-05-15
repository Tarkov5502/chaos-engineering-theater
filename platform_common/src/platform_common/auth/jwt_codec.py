"""JWT encode/decode for the platform's token shape.

Token shape (claims):

  iss   "platform.user-service"
  aud   "platform"
  sub   <user id, UUID string>
  iat   <unix int>
  exp   <unix int>
  nbf   <unix int = iat>
  jti   <opaque, 128 bits, base64url-without-padding>
  scope <space-separated scopes>
  kid   (in the JOSE header, not the body)

The encoder pulls the signing key from a `KeyRing.current`; the decoder
reads the `kid` header, looks up the verifying key, and rejects the token
if the `kid` isn't in the ring or if any of `iss`, `aud`, `exp`, `nbf` is
wrong. Algorithm is pinned — we pass `algorithms=[JWT_ALGORITHM]` so PyJWT
will reject `alg: "none"` and HS-vs-RS confusion attempts.
"""
from __future__ import annotations

import secrets
import time
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from typing import Final

import jwt as pyjwt
from jwt.exceptions import InvalidTokenError, PyJWTError

from .keyring import JWT_ALGORITHM, KeyRing

ISSUER: Final[str] = "platform.user-service"
AUDIENCE: Final[str] = "platform"
DEFAULT_TTL_SEC: Final[int] = 900  # 15 minutes — short enough that revocation lag is bounded


@dataclass(frozen=True)
class TokenClaims:
    sub: str
    scope: str = ""
    ttl_sec: int = DEFAULT_TTL_SEC


@dataclass(frozen=True)
class DecodedToken:
    sub: str
    scope: tuple[str, ...]
    kid: str
    jti: str
    issued_at: int
    expires_at: int


class TokenInvalid(Exception):
    """The token failed to verify or violates a claim constraint."""


def _new_jti() -> str:
    return urlsafe_b64encode(secrets.token_bytes(16)).rstrip(b"=").decode()


def encode(ring: KeyRing, claims: TokenClaims, *, now: int | None = None) -> str:
    """Sign a new token using the ring's current key.

    `now` is exposed only so tests can pin the clock; production callers
    should leave it None.
    """
    now = now if now is not None else int(time.time())
    key = ring.current
    if key.private_pem is None:
        # Defensive — a verify-only ring would be a configuration bug at
        # the issuing service, and we want it to fail loudly at startup
        # rather than silently emit unsigned tokens.
        raise RuntimeError(f"keyring entry kid={key.kid} has no private key; cannot sign")

    payload = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": claims.sub,
        "iat": now,
        "nbf": now,
        "exp": now + claims.ttl_sec,
        "jti": _new_jti(),
        "scope": claims.scope,
    }
    return pyjwt.encode(
        payload,
        key.private_pem,
        algorithm=JWT_ALGORITHM,
        headers={"kid": key.kid},
    )


def decode(ring: KeyRing, token: str, *, leeway_sec: int = 30) -> DecodedToken:
    """Verify and decode a token.

    Raises `TokenInvalid` on any failure. The caller should turn that into
    a 401. Leeway tolerates small clock skew between services.
    """
    try:
        header = pyjwt.get_unverified_header(token)
    except PyJWTError as e:
        raise TokenInvalid("malformed header") from e

    kid = header.get("kid")
    if not isinstance(kid, str):
        raise TokenInvalid("missing kid")

    entry = ring.get(kid)
    if entry is None:
        # Most common failure mode after a rotation; chaos-controller's
        # expire_jwt scenario walks this path explicitly.
        raise TokenInvalid(f"unknown kid {kid}")

    try:
        body = pyjwt.decode(
            token,
            entry.public_pem,
            algorithms=[JWT_ALGORITHM],
            audience=AUDIENCE,
            issuer=ISSUER,
            leeway=leeway_sec,
            options={"require": ["sub", "iat", "exp", "nbf", "iss", "aud", "jti"]},
        )
    except InvalidTokenError as e:
        raise TokenInvalid(str(e)) from e

    scope_raw = body.get("scope", "")
    scopes = tuple(s for s in scope_raw.split(" ") if s) if isinstance(scope_raw, str) else ()
    return DecodedToken(
        sub=str(body["sub"]),
        scope=scopes,
        kid=kid,
        jti=str(body["jti"]),
        issued_at=int(body["iat"]),
        expires_at=int(body["exp"]),
    )
