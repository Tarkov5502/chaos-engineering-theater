"""Shared pytest fixtures.

The RSA key fixture is deliberately a *test* key — 2048-bit, generated at
test-collection time. Never use it for anything but tests.
"""
from __future__ import annotations

import time
from typing import Iterable

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from platform_common.auth.keyring import KeyEntry, KeyRing


def _generate_rsa_pem_pair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = (
        key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )
    return private_pem, public_pem


@pytest.fixture(scope="session")
def rsa_pair_v1() -> tuple[str, str]:
    return _generate_rsa_pem_pair()


@pytest.fixture(scope="session")
def rsa_pair_v2() -> tuple[str, str]:
    return _generate_rsa_pem_pair()


@pytest.fixture
def keyring_v1(rsa_pair_v1: tuple[str, str]) -> KeyRing:
    priv, pub = rsa_pair_v1
    ring = KeyRing(trust_window_sec=3600)
    ring.install(
        KeyEntry(kid="v1", public_pem=pub, private_pem=priv, created_at_unix=time.time()),
        make_current=True,
    )
    return ring


@pytest.fixture
def keyring_rotated(
    rsa_pair_v1: tuple[str, str], rsa_pair_v2: tuple[str, str]
) -> KeyRing:
    """A ring that has been rotated from v1 → v2, with both kids trusted."""
    priv1, pub1 = rsa_pair_v1
    priv2, pub2 = rsa_pair_v2
    now = time.time()
    ring = KeyRing(trust_window_sec=3600)
    ring.install(
        KeyEntry(kid="v1", public_pem=pub1, private_pem=priv1, created_at_unix=now - 60),
        make_current=False,
    )
    ring.install(
        KeyEntry(kid="v2", public_pem=pub2, private_pem=priv2, created_at_unix=now),
        make_current=True,
    )
    # install above set v2 current; manually ensure v1 is non-current.
    return ring
