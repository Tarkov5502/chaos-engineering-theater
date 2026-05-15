"""End-to-end auth flow: register → login → refresh → rotate keys → login again.

These tests exercise the contract the chaos-controller assumes:
  * a JWT with the current kid verifies
  * after rotate, old kid still in trust window verifies
  * an old refresh token is one-shot
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from platform_common.auth.jwt_codec import decode

from user_service.main import AppState


def _register_and_login(client: TestClient) -> dict[str, str]:
    resp = client.post(
        "/users",
        json={
            "email": "ada@example.com",
            "password": "correct-horse-battery-staple",
            "display_name": "Ada Lovelace",
        },
    )
    assert resp.status_code == 201, resp.text
    resp = client.post(
        "/auth/login",
        json={"email": "ada@example.com", "password": "correct-horse-battery-staple"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_login_issues_pair(client: TestClient, state: AppState) -> None:
    tokens = _register_and_login(client)
    assert tokens["token_type"] == "Bearer"
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    # The access token verifies against the live ring.
    decoded = decode(state.ring, tokens["access_token"])
    assert decoded.scope == ("user",)


def test_login_rejects_bad_password(client: TestClient) -> None:
    client.post(
        "/users",
        json={"email": "ada@example.com", "password": "ten-character-x"},
    )
    resp = client.post(
        "/auth/login",
        json={"email": "ada@example.com", "password": "wrong-password-here"},
    )
    assert resp.status_code == 401
    assert resp.headers["content-type"].startswith("application/problem+json")


def test_login_unknown_email_returns_401(client: TestClient) -> None:
    resp = client.post(
        "/auth/login",
        json={"email": "no-such@example.com", "password": "anything-here"},
    )
    assert resp.status_code == 401


def test_refresh_rotates_token(client: TestClient) -> None:
    tokens = _register_and_login(client)
    r1 = tokens["refresh_token"]
    resp = client.post("/auth/refresh", json={"refresh_token": r1})
    assert resp.status_code == 200
    new_tokens = resp.json()
    assert new_tokens["refresh_token"] != r1
    # The old refresh token is now invalid (one-shot).
    resp2 = client.post("/auth/refresh", json={"refresh_token": r1})
    assert resp2.status_code == 401


def test_rotate_keys_changes_current_kid(client: TestClient, state: AppState) -> None:
    """After /auth/rotate-keys, new tokens must be signed with the new kid;
    tokens signed before rotation must still verify."""
    tokens = _register_and_login(client)
    old_access = tokens["access_token"]
    decoded_before = decode(state.ring, old_access)

    resp = client.post("/auth/rotate-keys")
    assert resp.status_code == 200
    rotated = resp.json()
    assert rotated["previous_kid"] != rotated["new_kid"]

    # Old token still verifies because the previous kid stays in the ring
    # until pruned.
    assert decode(state.ring, old_access).kid == decoded_before.kid

    # A fresh login uses the new kid.
    resp = client.post(
        "/auth/login",
        json={"email": "ada@example.com", "password": "correct-horse-battery-staple"},
    )
    new_access = resp.json()["access_token"]
    assert decode(state.ring, new_access).kid == rotated["new_kid"]


def test_jwks_exposes_public_keys(client: TestClient) -> None:
    resp = client.get("/.well-known/jwks.json")
    assert resp.status_code == 200
    body = resp.json()
    assert "keys" in body
    assert len(body["keys"]) >= 1
    first = body["keys"][0]
    assert first["kty"] == "RSA"
    assert first["alg"] == "RS256"
    assert first["use"] == "sig"
    assert first["kid"].startswith("v")


def test_user_create_duplicates_409(client: TestClient) -> None:
    payload = {"email": "dup@example.com", "password": "ten-character-x"}
    assert client.post("/users", json=payload).status_code == 201
    assert client.post("/users", json=payload).status_code == 409
