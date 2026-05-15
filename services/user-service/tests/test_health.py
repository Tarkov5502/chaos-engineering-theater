from __future__ import annotations

from fastapi.testclient import TestClient


def test_live(client: TestClient) -> None:
    assert client.get("/health/live").status_code == 200


def test_ready_after_bootstrap(client: TestClient) -> None:
    r = client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["kid"].startswith("v")


def test_metrics_endpoint(client: TestClient) -> None:
    r = client.get("/metrics")
    assert r.status_code == 200
    # Prometheus text-format always begins with `# HELP` lines.
    assert r.text.startswith("# HELP")
    assert r.headers["content-type"].startswith("text/plain")
