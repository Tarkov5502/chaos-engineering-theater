"""user-service entry point.

This file builds the FastAPI app and wires together the dependencies.
Endpoints live in `routes.*` modules to keep main thin.

Lifespan responsibilities:
  * load the keyring from the configured key store
  * pick a UserRepo (Postgres if DSN set, in-memory otherwise)
  * pick a RefreshStore (Postgres in real life; in-memory here)
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from platform_common.auth.keyring import KeyRing
from platform_common.http.security import SecurityConfig, SecurityHeadersMiddleware
from platform_common.observability.correlation import CorrelationIdMiddleware
from platform_common.observability.telemetry import mount as mount_metrics

from .keystore import InMemoryKeyMaterialStore, KeyMaterialStore, bootstrap
from .refresh_store import InMemoryRefreshStore, RefreshStore
from .repo import InMemoryUserRepo, UserRepo
from .routes import auth, health, jwks, users
from .settings import Settings, load

logger = logging.getLogger("user_service")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@dataclass
class AppState:
    settings: Settings
    ring: KeyRing
    repo: UserRepo
    refresh: RefreshStore
    keystore: KeyMaterialStore


async def _build_state(settings: Settings) -> AppState:
    keystore = InMemoryKeyMaterialStore()
    ring = await bootstrap(keystore, trust_window_sec=settings.keyring_trust_window_sec)

    repo: UserRepo
    if settings.postgres_dsn:
        # Lazy import: don't pull asyncpg into the test process.
        import asyncpg

        from .repo import PostgresUserRepo

        pool = await asyncpg.create_pool(dsn=settings.postgres_dsn, min_size=1, max_size=10)
        repo = PostgresUserRepo(pool=pool)  # type: ignore[arg-type]
    else:
        logger.warning("USR_POSTGRES_DSN not set — using in-memory user repo (dev only)")
        repo = InMemoryUserRepo()

    refresh = InMemoryRefreshStore()
    return AppState(settings=settings, ring=ring, repo=repo, refresh=refresh, keystore=keystore)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load()
    state = await _build_state(settings)
    app.state.platform = state  # type: ignore[attr-defined]
    logger.info("user-service ready: kid=%s repo=%s", state.ring.current_kid, type(state.repo).__name__)
    try:
        yield
    finally:
        # If a real Postgres pool was created, close it. Best-effort.
        pool = getattr(state.repo, "pool", None)
        if pool is not None and hasattr(pool, "close"):
            try:
                await pool.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning("pg pool close failed: %s", exc)


def build_app(*, settings: Settings | None = None, state: AppState | None = None) -> FastAPI:
    """Construct a FastAPI app. `state` lets tests inject a pre-built
    AppState so they don't need the lifespan path."""

    if state is None:
        the_lifespan = lifespan
    else:
        @asynccontextmanager
        async def the_lifespan(app: FastAPI) -> AsyncIterator[None]:
            app.state.platform = state  # type: ignore[attr-defined]
            yield

    app = FastAPI(
        title="user-service",
        version="0.1.0",
        lifespan=the_lifespan,
    )
    cors_origins = settings.allowed_origins if settings else ["http://localhost:8000"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, config=SecurityConfig())

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(jwks.router)
    mount_metrics(app)
    return app


app = build_app()
