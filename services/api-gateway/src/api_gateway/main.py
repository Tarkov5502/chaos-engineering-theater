"""api-gateway entry point."""
from __future__ import annotations

import logging
from base64 import urlsafe_b64decode
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator

import httpx
import redis.asyncio as aioredis
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from platform_common.auth.keyring import KeyRing
from platform_common.http.rate_limit import RateLimiter, SlidingWindowLimiter
from platform_common.http.security import SecurityConfig, SecurityHeadersMiddleware
from platform_common.observability.correlation import CorrelationIdMiddleware
from platform_common.observability.telemetry import mount as mount_metrics

from .guards import GuardRegistry
from .jwks_loader import JwksRefresher
from .proxy import proxy
from .settings import Settings

logger = logging.getLogger("api_gateway")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@dataclass
class AppState:
    settings: Settings
    ring: KeyRing
    rate_limiter: RateLimiter
    guards: GuardRegistry
    http: httpx.AsyncClient
    mesh_secret: bytes
    jwks: JwksRefresher | None
    redis: aioredis.Redis | None


def _decode_mesh_secret(b64: str) -> bytes:
    pad = "=" * (-len(b64) % 4)
    return urlsafe_b64decode(b64 + pad)


async def _build_state(settings: Settings) -> AppState:
    ring = KeyRing(trust_window_sec=3600)

    redis_client: aioredis.Redis | None = None
    rate_limiter: RateLimiter
    try:
        redis_client = aioredis.from_url(settings.redis_url, decode_responses=False)
        # touch it; if it can't connect, fall back immediately so we don't
        # let one broken Redis crash the gateway.
        await redis_client.ping()
        rate_limiter = SlidingWindowLimiter(
            redis_client,
            limit=settings.rate_limit_per_minute,
            window_sec=settings.rate_limit_window_sec,
        )
    except Exception as e:
        logger.warning("redis unreachable (%s) — gateway will rate-limit in-memory only", e)
        from platform_common.http.rate_limit import InMemoryRateLimiter

        rate_limiter = InMemoryRateLimiter(
            limit=settings.rate_limit_per_minute,
            window_sec=settings.rate_limit_window_sec,
        )
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:  # noqa: BLE001
                pass
            redis_client = None

    guards = GuardRegistry()
    # Distinct breaker/bulkhead per *upstream name*, not per prefix.
    for u in settings.upstreams:
        if guards.get(u.name) is None:
            guards.install(
                u.name,
                bulkhead_size=u.bulkhead,
                breaker_threshold=u.breaker_threshold,
                breaker_reset_sec=u.breaker_reset_sec,
            )

    http_client = httpx.AsyncClient(limits=httpx.Limits(max_connections=200, max_keepalive_connections=50))

    jwks = JwksRefresher(http_client, settings.jwks_url, ring, settings.jwks_refresh_sec)
    await jwks.start()

    return AppState(
        settings=settings,
        ring=ring,
        rate_limiter=rate_limiter,
        guards=guards,
        http=http_client,
        mesh_secret=_decode_mesh_secret(settings.mesh_secret_b64),
        jwks=jwks,
        redis=redis_client,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    state = await _build_state(Settings())
    app.state.platform = state  # type: ignore[attr-defined]
    try:
        yield
    finally:
        if state.jwks is not None:
            await state.jwks.stop()
        await state.http.aclose()
        if state.redis is not None:
            try:
                await state.redis.aclose()
            except Exception:  # noqa: BLE001
                pass


def build_app(*, state: AppState | None = None) -> FastAPI:
    if state is None:
        the_lifespan = lifespan
    else:
        @asynccontextmanager
        async def the_lifespan(app: FastAPI) -> AsyncIterator[None]:
            app.state.platform = state  # type: ignore[attr-defined]
            yield

    app = FastAPI(title="api-gateway", version="0.1.0", lifespan=the_lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False,
    )
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, config=SecurityConfig())

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    async def ready(request: Request) -> dict[str, str | int]:
        s = request.app.state.platform
        return {"status": "ok", "upstreams": len(s.guards.names()), "ring_keys": len(s.ring.kids())}

    mount_metrics(app)

    # Catch-all proxy. FastAPI matches more specific routes first, so the
    # /health/* and /metrics routes win without an extra exclusion list.
    app.add_route("/{full_path:path}", proxy, methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    return app


app = build_app()
