"""task-service tests — CRUD path + mesh-sig enforcement + payments breaker."""
from __future__ import annotations

import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from base64 import urlsafe_b64decode

from platform_common.auth.mesh import MeshIdentity, sign

from task_service.main import AppState, build_app
from task_service.settings import Settings


def mesh_headers(*, sub: uuid.UUID | None = None, scope: tuple[str, ...] = ("user",)) -> dict[str, str]:
    settings = Settings()
    pad = "=" * (-len(settings.mesh_secret_b64) % 4)
    secret = urlsafe_b64decode(settings.mesh_secret_b64 + pad)
    return sign(
        MeshIdentity(sub=str(sub or uuid.uuid4()), scope=scope, kid="v1", request_id="test-req"),
        secret,
    )


def test_unsigned_request_rejected(client: TestClient) -> None:
    r = client.get("/tasks")
    assert r.status_code == 401


def test_create_and_list_task(client: TestClient) -> None:
    owner = uuid.uuid4()
    h = mesh_headers(sub=owner)
    r = client.post("/tasks", json={"title": "ship it"}, headers=h)
    assert r.status_code == 201, r.text
    task_id = r.json()["id"]
    assert r.json()["owner_id"] == str(owner)
    # Resign because the timestamp moves; in real ops the gateway resigns
    # every internal call so this matches production.
    r = client.get("/tasks", headers=mesh_headers(sub=owner))
    assert r.status_code == 200
    assert any(t["id"] == task_id for t in r.json())


def test_other_user_cannot_see_task(client: TestClient) -> None:
    owner = uuid.uuid4()
    stranger = uuid.uuid4()
    r = client.post("/tasks", json={"title": "secret"}, headers=mesh_headers(sub=owner))
    task_id = r.json()["id"]
    r = client.get(f"/tasks/{task_id}", headers=mesh_headers(sub=stranger))
    assert r.status_code == 403


def test_update_task_status(client: TestClient) -> None:
    owner = uuid.uuid4()
    r = client.post("/tasks", json={"title": "draft"}, headers=mesh_headers(sub=owner))
    task_id = r.json()["id"]
    r = client.patch(
        f"/tasks/{task_id}", json={"status": "done"}, headers=mesh_headers(sub=owner)
    )
    assert r.status_code == 200
    assert r.json()["status"] == "done"


def test_payment_charge_happy_path(client: TestClient) -> None:
    owner = uuid.uuid4()
    r = client.post(
        "/projects/charge",
        json={"amount_cents": 9900, "idempotency_key": "key-1234567"},
        headers=mesh_headers(sub=owner),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["queued"] is False


def test_payment_breaker_queues_on_outage(state: AppState) -> None:
    """5 failing upstream calls trip the breaker; the 6th charge is queued
    with its idempotency key (matches `third_party_outage` narration)."""

    def fail_502(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(502)

    state.http = httpx.AsyncClient(transport=httpx.MockTransport(fail_502))
    state.payments.http = state.http
    app = build_app(state=state)
    with TestClient(app) as c:
        owner = uuid.uuid4()
        for i in range(5):
            r = c.post(
                "/projects/charge",
                json={"amount_cents": 100, "idempotency_key": f"k-attempt-{i:04d}"},
                headers=mesh_headers(sub=owner),
            )
            assert r.status_code == 200
            assert r.json()["status"] == "queued"
        # Breaker should be open now; 6th charge is also queued, but the
        # underlying http call was not made (this is the speed difference
        # the chaos narration calls out).
        r = c.post(
            "/projects/charge",
            json={"amount_cents": 100, "idempotency_key": "k-after-open"},
            headers=mesh_headers(sub=owner),
        )
        assert r.json()["status"] == "queued"


def test_idempotency_dedupes(client: TestClient) -> None:
    owner = uuid.uuid4()
    body = {"amount_cents": 100, "idempotency_key": "same-key-xyz"}
    h = mesh_headers(sub=owner)
    r1 = client.post("/projects/charge", json=body, headers=h)
    assert r1.json()["status"] == "ok"
    r2 = client.post("/projects/charge", json=body, headers=mesh_headers(sub=owner))
    assert r2.json()["status"] == "duplicate"


def test_health_endpoints_open(client: TestClient) -> None:
    """Probes don't carry mesh signatures and must still respond."""
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    assert client.get("/metrics").status_code == 200
