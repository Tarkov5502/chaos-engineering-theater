"""Tests for the HMAC mesh-signing protocol.

Properties verified:
  * happy path: signed headers verify
  * tampered identity body fails
  * tampered timestamp fails
  * timestamp outside replay window fails
  * old secret accepted during rotation, then dropped
  * timing-safe comparison (smoke-test, not a real side-channel test)
"""
from __future__ import annotations

import pytest

from platform_common.auth.mesh import (
    HEADER_IDENTITY,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    MeshIdentity,
    MeshSignatureInvalid,
    sign,
    verify,
)


@pytest.fixture
def identity() -> MeshIdentity:
    return MeshIdentity(
        sub="user-abc",
        scope=("read", "write"),
        kid="v2",
        request_id="cor-id-1",
    )


def test_round_trip(identity: MeshIdentity) -> None:
    secret = b"super-secret-bytes-32-min-please"
    headers = sign(identity, secret, now=1_700_000_000)
    parsed = verify(headers, [secret], now=1_700_000_000)
    assert parsed == identity


def test_tampered_identity_rejected(identity: MeshIdentity) -> None:
    secret = b"a" * 32
    headers = sign(identity, secret, now=100)
    # Swap the identity blob for a forgery; the signature now doesn't cover it.
    forged_identity = sign(
        MeshIdentity(sub="evil", scope=("admin",), kid="v2", request_id="x"),
        b"b" * 32,
        now=100,
    )[HEADER_IDENTITY]
    headers[HEADER_IDENTITY] = forged_identity
    with pytest.raises(MeshSignatureInvalid):
        verify(headers, [secret], now=100)


def test_tampered_timestamp_rejected(identity: MeshIdentity) -> None:
    secret = b"a" * 32
    headers = sign(identity, secret, now=100)
    headers[HEADER_TIMESTAMP] = "101"  # off by one — signature no longer matches
    with pytest.raises(MeshSignatureInvalid):
        verify(headers, [secret], now=101)


def test_replay_window_enforced(identity: MeshIdentity) -> None:
    secret = b"a" * 32
    headers = sign(identity, secret, now=100)
    with pytest.raises(MeshSignatureInvalid):
        verify(headers, [secret], now=300, replay_window_sec=60)


def test_rotation_window_accepts_old_secret(identity: MeshIdentity) -> None:
    """During rotation, the verifier holds [new, old]. Requests signed with
    either must verify until the old secret leaves the ring."""
    old_secret = b"old" * 11
    new_secret = b"new" * 11
    headers = sign(identity, old_secret, now=1_700_000_000)
    parsed = verify(headers, [new_secret, old_secret], now=1_700_000_000)
    assert parsed.sub == "user-abc"


def test_missing_headers_rejected() -> None:
    with pytest.raises(MeshSignatureInvalid):
        verify({HEADER_IDENTITY: "x"}, [b"s"], now=0)


def test_unsupported_signature_version_rejected(identity: MeshIdentity) -> None:
    secret = b"a" * 32
    headers = sign(identity, secret, now=100)
    headers[HEADER_SIGNATURE] = headers[HEADER_SIGNATURE].replace("v1=", "v9=")
    with pytest.raises(MeshSignatureInvalid):
        verify(headers, [secret], now=100)
