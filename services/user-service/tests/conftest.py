"""Fixtures wire a self-contained AppState backed by in-memory stores."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from user_service.keystore import InMemoryKeyMaterialStore, bootstrap
from user_service.main import AppState, build_app
from user_service.refresh_store import InMemoryRefreshStore
from user_service.repo import InMemoryUserRepo
from user_service.settings import Settings


@pytest.fixture
async def state() -> AppState:
    settings = Settings(
        access_token_ttl_sec=300,
        refresh_token_ttl_sec=3600,
        keyring_trust_window_sec=300,
    )
    keystore = InMemoryKeyMaterialStore()
    ring = await bootstrap(keystore, trust_window_sec=settings.keyring_trust_window_sec)
    return AppState(
        settings=settings,
        ring=ring,
        repo=InMemoryUserRepo(),
        refresh=InMemoryRefreshStore(),
        keystore=keystore,
    )


@pytest.fixture
def client(state: AppState):
    app = build_app(settings=state.settings, state=state)
    # TestClient only runs lifespan when used as a context manager — without
    # the `with`, app.state.platform never gets populated.
    with TestClient(app) as c:
        yield c
