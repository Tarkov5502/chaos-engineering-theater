"""Fixtures for task-service tests."""
from __future__ import annotations

import uuid
from base64 import urlsafe_b64decode

import httpx
import pytest
from fastapi.testclient import TestClient

from platform_common.auth.mesh import MeshIdentity, sign
from platform_common.http.breaker import CircuitBreaker

from task_service.main import AppState, build_app
from task_service.payments import PaymentGateway
from task_service.repo import InMemoryTaskRepo
from task_service.settings import Settings


def _b64(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return urlsafe_b64decode(s + pad)


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def http_mock_handler():
    """Default handler: payment provider returns 200 with a synthetic id."""

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "ch_test_001"})

    return handler


@pytest.fixture
def state(settings: Settings, http_mock_handler) -> AppState:
    transport = httpx.MockTransport(http_mock_handler)
    http = httpx.AsyncClient(transport=transport)
    breaker = CircuitBreaker(
        target="payments",
        failure_threshold=settings.payment_breaker_threshold,
        reset_after_sec=settings.payment_breaker_reset_sec,
    )
    return AppState(
        settings=settings,
        repo=InMemoryTaskRepo(),
        http=http,
        payments=PaymentGateway(http=http, breaker=breaker, provider_url=settings.payment_provider_url),
    )


@pytest.fixture
def client(state: AppState):
    app = build_app(state=state)
    with TestClient(app) as c:
        yield c


def mesh_headers(*, sub: uuid.UUID | None = None, secret_b64: str | None = None, scope: tuple[str, ...] = ("user",)) -> dict[str, str]:
    settings = Settings()
    secret = _b64(secret_b64 or settings.mesh_secret_b64)
    return sign(
        MeshIdentity(
            sub=str(sub or uuid.uuid4()),
            scope=scope,
            kid="v1",
            request_id="test-req",
        ),
        secret,
    )
