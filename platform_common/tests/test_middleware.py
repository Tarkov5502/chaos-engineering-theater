"""Tests for the FastAPI middleware: security headers + correlation id."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_common.http.security import SecurityConfig, SecurityHeadersMiddleware
from platform_common.observability.correlation import (
    HEADER,
    CorrelationIdMiddleware,
    current,
)


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, config=SecurityConfig())

    @app.get("/ping")
    def ping() -> dict[str, str | None]:
        return {"cid": current()}

    return app


def test_security_headers_emitted() -> None:
    client = TestClient(_app())
    r = client.get("/ping")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "Strict-Transport-Security" in r.headers
    assert "Content-Security-Policy" in r.headers


def test_correlation_id_assigned_when_missing() -> None:
    client = TestClient(_app())
    r = client.get("/ping")
    cid = r.headers[HEADER]
    assert cid
    assert r.json()["cid"] == cid


def test_correlation_id_echoed_when_provided() -> None:
    client = TestClient(_app())
    r = client.get("/ping", headers={HEADER: "abc-123"})
    assert r.headers[HEADER] == "abc-123"
    assert r.json()["cid"] == "abc-123"


def test_unsafe_correlation_id_replaced() -> None:
    client = TestClient(_app())
    r = client.get("/ping", headers={HEADER: "evil; rm -rf /"})
    cid = r.headers[HEADER]
    assert cid != "evil; rm -rf /"
    assert cid  # auto-generated replacement
