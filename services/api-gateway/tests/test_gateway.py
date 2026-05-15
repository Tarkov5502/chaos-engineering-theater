"""api-gateway integration tests.

Each test pins one resilience behaviour the chaos-controller narrates:
  * public route proxies through without auth
  * protected route requires auth
  * bad token → 401
  * rate limit returns 429 + Retry-After
  * upstream timeout → 504
  * breaker trips after N failures
"""
from __future__ import annotations

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from platform_common.auth.jwt_codec import TokenClaims, encode as _encode

from api_gateway.main import AppState, build_app
from api_gateway.settings import Settings


def issue_token(ring, *, sub: str = "u1", scope: str = "user") -> str:
    return _encode(ring, TokenClaims(sub=sub, scope=scope))


def test_health_live(client) -> None:
    assert client.get("/health/live").status_code == 200


def test_public_route_proxies_through(client) -> None:
    # /auth/login is in the public-prefix list and routes to user-service.
    r = client.post("/auth/login", json={"any": "body"})
    assert r.status_code == 200
    assert r.json()["path"] == "/auth/login"


def test_protected_route_requires_bearer(client) -> None:
    r = client.get("/tasks")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")


def test_protected_route_accepts_valid_token(client, state: AppState) -> None:
    token = issue_token(state.ring)
    r = client.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_protected_route_rejects_bad_token(client) -> None:
    r = client.get("/tasks", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401


def test_rate_limit_returns_429(client, state: AppState) -> None:
    """`rate_limit_per_minute=3` per the fixture — fourth call should 429."""
    token = issue_token(state.ring)
    headers = {"Authorization": f"Bearer {token}"}
    statuses = [client.get("/tasks", headers=headers).status_code for _ in range(4)]
    assert statuses[:3] == [200, 200, 200]
    assert statuses[3] == 429
    # Should include Retry-After.
    r = client.get("/tasks", headers=headers)
    assert r.status_code == 429
    assert r.headers.get("Retry-After")


def test_upstream_timeout_returns_504(state: AppState, settings: Settings, ring) -> None:
    """Simulate the upstream hanging long enough to trip the timeout."""

    async def slow(_request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("simulated")

    state.http = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    app = build_app(state=state)
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        token = issue_token(ring)
        r = c.get("/tasks", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 504


def test_breaker_opens_after_consecutive_failures(state: AppState, ring) -> None:
    """5 consecutive 502s should open the task-service breaker; the next
    call returns 503 fast without touching the transport again."""
    calls = 0

    def always_fails(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("simulated")

    state.http = httpx.AsyncClient(transport=httpx.MockTransport(always_fails))
    # Reset rate limit so 5 calls fit.
    from platform_common.http.rate_limit import InMemoryRateLimiter
    state.rate_limiter = InMemoryRateLimiter(limit=100, window_sec=60)
    app = build_app(state=state)
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        token = issue_token(ring)
        for _ in range(5):
            r = c.get("/tasks", headers={"Authorization": f"Bearer {token}"})
            assert r.status_code == 502

        # 6th call should be rejected fast by the breaker — note `calls`
        # doesn't go up.
        before = calls
        r = c.get("/tasks", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 503
        assert "breaker" in r.json()["title"].lower()
        assert calls == before, "breaker should reject without re-calling upstream"


def test_oversized_body_rejected(client, state: AppState) -> None:
    token = issue_token(state.ring)
    huge = "x" * (state.settings.body_size_limit_bytes + 1)
    r = client.post(
        "/tasks",
        headers={"Authorization": f"Bearer {token}", "Content-Length": str(len(huge))},
        content=huge,
    )
    assert r.status_code == 413


def test_mesh_signature_added_to_protected_calls(state: AppState, ring) -> None:
    """Internal calls must carry mesh headers signed by the gateway's secret."""
    seen_headers: dict[str, str] = {}

    def capture(request: httpx.Request) -> httpx.Response:
        seen_headers.update(request.headers)
        return httpx.Response(200, json={"ok": True})

    state.http = httpx.AsyncClient(transport=httpx.MockTransport(capture))
    app = build_app(state=state)
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        r = c.get(
            "/tasks",
            headers={"Authorization": f"Bearer {issue_token(ring)}"},
        )
    assert r.status_code == 200
    assert "x-platform-mesh-signature" in {k.lower() for k in seen_headers}
    assert "x-platform-mesh-identity" in {k.lower() for k in seen_headers}
