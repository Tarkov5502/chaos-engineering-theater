"""Fixtures for api-gateway tests.

The gateway is the most interconnected service: it speaks to user-service
(JWKS), the rate limiter (Redis or in-memory), and every backend. Tests
build a fully self-contained AppState backed by in-memory replacements,
and mount a fake HTTP transport via httpx's MockTransport so we never hit
the network.
"""
from __future__ import annotations

import time
from base64 import urlsafe_b64decode

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from platform_common.auth.keyring import KeyEntry, KeyRing
from platform_common.http.rate_limit import InMemoryRateLimiter

from api_gateway.guards import GuardRegistry
from api_gateway.main import AppState, build_app
from api_gateway.settings import Settings


@pytest.fixture(scope="session")
def rsa_pair() -> tuple[str, str]:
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


@pytest.fixture
def ring(rsa_pair: tuple[str, str]) -> KeyRing:
    priv, pub = rsa_pair
    r = KeyRing(trust_window_sec=3600)
    r.install(
        KeyEntry(kid="v1", public_pem=pub, private_pem=priv, created_at_unix=time.time()),
        make_current=True,
    )
    return r


@pytest.fixture
def settings() -> Settings:
    return Settings(rate_limit_per_minute=3, rate_limit_window_sec=10)


@pytest.fixture
def upstream_responder():
    """Default: every upstream call returns a 200 echoing the path.

    Tests override this by replacing the value before the client is built.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"path": request.url.path, "method": request.method})

    return handler


@pytest.fixture
def state(settings: Settings, ring: KeyRing, upstream_responder) -> AppState:
    guards = GuardRegistry()
    for u in settings.upstreams:
        if guards.get(u.name) is None:
            guards.install(
                u.name,
                bulkhead_size=u.bulkhead,
                breaker_threshold=u.breaker_threshold,
                breaker_reset_sec=u.breaker_reset_sec,
            )
    transport = httpx.MockTransport(upstream_responder)
    http = httpx.AsyncClient(transport=transport)
    secret = urlsafe_b64decode(settings.mesh_secret_b64 + "=" * (-len(settings.mesh_secret_b64) % 4))
    return AppState(
        settings=settings,
        ring=ring,
        rate_limiter=InMemoryRateLimiter(
            limit=settings.rate_limit_per_minute,
            window_sec=settings.rate_limit_window_sec,
        ),
        guards=guards,
        http=http,
        mesh_secret=secret,
        jwks=None,
        redis=None,
    )


@pytest.fixture
def client(state: AppState):
    app = build_app(state=state)
    with TestClient(app) as c:
        yield c


