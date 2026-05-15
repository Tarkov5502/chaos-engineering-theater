"""Keyring + JWT codec tests.

These tests are the security-critical ones for the platform's edge-auth
trust model. The chaos-controller's `expire_jwt` narration is the
behavioural contract we honour here:

  "jwt-keyring/user-service: rotated current_kid k1 → k2"
  "jwt-keyring/api-gateway: removed kid k1 from trust list"
  "api-gateway: 401 unauthorized — kid=k1 not in trust list"
"""
from __future__ import annotations

import time

import pytest

from platform_common.auth.jwt_codec import (
    DEFAULT_TTL_SEC,
    TokenClaims,
    TokenInvalid,
    decode,
    encode,
)
from platform_common.auth.keyring import KeyEntry, KeyRing


def test_encode_decode_round_trip(keyring_v1: KeyRing) -> None:
    token = encode(keyring_v1, TokenClaims(sub="user-123", scope="read write"))
    decoded = decode(keyring_v1, token)
    assert decoded.sub == "user-123"
    assert decoded.scope == ("read", "write")
    assert decoded.kid == "v1"


def test_token_uses_current_kid_after_rotation(keyring_rotated: KeyRing) -> None:
    """After rotation, new tokens must be signed with the current kid."""
    token = encode(keyring_rotated, TokenClaims(sub="u1"))
    decoded = decode(keyring_rotated, token)
    assert decoded.kid == "v2"


def test_old_tokens_still_verify_during_trust_window(keyring_rotated: KeyRing) -> None:
    """The narration says clients with old tokens can keep using them until
    they refresh — that requires the old kid to remain trusted."""
    # Sign with v1 explicitly by temporarily making it current, then rotate
    # back to v2 (simulates an old token still in circulation).
    ring = keyring_rotated
    v1 = ring.get("v1")
    assert v1 is not None
    # Hand-construct a token signed by v1.
    import jwt as pyjwt

    payload = {
        "iss": "platform.user-service",
        "aud": "platform",
        "sub": "u1",
        "iat": int(time.time()),
        "nbf": int(time.time()),
        "exp": int(time.time()) + 60,
        "jti": "test",
        "scope": "",
    }
    assert v1.private_pem is not None
    token_v1 = pyjwt.encode(
        payload, v1.private_pem, algorithm="RS256", headers={"kid": "v1"}
    )
    decoded = decode(ring, token_v1)
    assert decoded.kid == "v1"


def test_unknown_kid_rejected(keyring_v1: KeyRing) -> None:
    """The expired-kid scenario: token comes in with kid=v0, ring has no v0."""
    import jwt as pyjwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    # Forge a token signed by a key not in the ring.
    rogue = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rogue_priv = rogue.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    token = pyjwt.encode(
        {
            "iss": "platform.user-service",
            "aud": "platform",
            "sub": "u1",
            "iat": int(time.time()),
            "nbf": int(time.time()),
            "exp": int(time.time()) + 60,
            "jti": "x",
            "scope": "",
        },
        rogue_priv,
        algorithm="RS256",
        headers={"kid": "v0"},
    )
    with pytest.raises(TokenInvalid):
        decode(keyring_v1, token)


def test_alg_none_attack_rejected(keyring_v1: KeyRing) -> None:
    """Classic `alg: "none"` forgery must be rejected by the codec.

    PyJWT will already refuse this because we pinned `algorithms=["RS256"]`
    in decode(). This test documents the property in case anyone later
    'helpfully' broadens the allowed algorithms list.
    """
    import base64
    import json

    header = base64.urlsafe_b64encode(
        json.dumps({"alg": "none", "kid": "v1"}).encode()
    ).rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(
        json.dumps(
            {
                "iss": "platform.user-service",
                "aud": "platform",
                "sub": "u1",
                "iat": int(time.time()),
                "nbf": int(time.time()),
                "exp": int(time.time()) + 60,
                "jti": "x",
                "scope": "admin",
            }
        ).encode()
    ).rstrip(b"=").decode()
    forged = f"{header}.{payload}."
    with pytest.raises(TokenInvalid):
        decode(keyring_v1, forged)


def test_expired_token_rejected(keyring_v1: KeyRing) -> None:
    """A token whose `exp` is in the past must fail."""
    past = int(time.time()) - DEFAULT_TTL_SEC - 100
    token = encode(keyring_v1, TokenClaims(sub="u1"), now=past)
    with pytest.raises(TokenInvalid):
        decode(keyring_v1, token, leeway_sec=0)


def test_prune_expired_drops_old_non_current_keys() -> None:
    ring = KeyRing(trust_window_sec=10)
    # current key is fresh; old key well past the window
    ring.install(KeyEntry("v1", "pub-old", None, created_at_unix=time.time() - 600))
    # promoting v2 should be the new current
    ring.install(
        KeyEntry("v2", "pub-new", None, created_at_unix=time.time()),
        make_current=True,
    )
    removed = ring.prune_expired()
    assert "v1" in removed
    assert ring.get("v1") is None
    assert ring.get("v2") is not None
    assert ring.current_kid == "v2"


def test_prune_never_drops_current() -> None:
    """Even if the current key looks old, we never drop it — there's nothing
    to fall back to and emitting tokens signed by a dropped kid would be a bug."""
    ring = KeyRing(trust_window_sec=10)
    ring.install(KeyEntry("v1", "pub", "priv", created_at_unix=time.time() - 9999))
    removed = ring.prune_expired()
    assert removed == []
    assert ring.current_kid == "v1"
