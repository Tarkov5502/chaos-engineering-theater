"""notification-service tests.

Hits the REST enqueue path (mesh-protected) and the WebSocket fan-out.
"""
from __future__ import annotations

import uuid
from base64 import urlsafe_b64decode

import pytest
from fastapi.testclient import TestClient

from platform_common.auth.mesh import MeshIdentity, sign

from notification_service.broadcaster import Broadcaster
from notification_service.consumer import LocalBus
from notification_service.main import AppState, build_app
from notification_service.settings import Settings


def _mesh(sub: str | None = None) -> dict[str, str]:
    settings = Settings()
    pad = "=" * (-len(settings.mesh_secret_b64) % 4)
    secret = urlsafe_b64decode(settings.mesh_secret_b64 + pad)
    return sign(
        MeshIdentity(sub=sub or str(uuid.uuid4()), scope=("user",), kid="v1", request_id="t"),
        secret,
    )


@pytest.fixture
def state() -> AppState:
    """Plain sync fixture — lifespan owns starting/stopping the consumer."""
    return AppState(settings=Settings(), broadcaster=Broadcaster(), consumer=LocalBus())


@pytest.fixture
def client(state: AppState):
    app = build_app(state=state)
    with TestClient(app) as c:
        yield c


def test_health_open(client: TestClient) -> None:
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200


def test_enqueue_requires_mesh(client: TestClient) -> None:
    r = client.post("/notifications", json={"kind": "x", "payload": {}})
    assert r.status_code == 401


def test_enqueue_accepts_with_mesh(client: TestClient) -> None:
    r = client.post(
        "/notifications",
        json={"kind": "task.completed", "payload": {"id": "abc"}},
        headers=_mesh(),
    )
    assert r.status_code == 202
    assert r.json()["accepted"] is True


def test_websocket_receives_published_event(client: TestClient) -> None:
    """Open a WS, enqueue, expect to receive."""
    with client.websocket_connect("/notifications/stream") as ws:
        # tiny grace so the subscriber registers before publish
        client.post(
            "/notifications",
            json={"kind": "ping", "payload": {"hello": "world"}},
            headers=_mesh(),
        )
        msg = ws.receive_json()
        assert msg["kind"] == "ping"
        assert msg["payload"]["hello"] == "world"
