"""notification-service entry point."""
from __future__ import annotations

import logging
import uuid
from base64 import urlsafe_b64decode
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect

from platform_common.auth.mesh import MeshIdentity, MeshSignatureInvalid, verify
from platform_common.http.request_log import RequestLogMiddleware
from platform_common.http.security import SecurityConfig, SecurityHeadersMiddleware
from platform_common.observability.correlation import CorrelationIdMiddleware
from platform_common.observability.logging import configure as configure_logging
from platform_common.observability.telemetry import mount as mount_metrics
from platform_common.observability.traceparent import TraceparentMiddleware
from platform_common.problem import from_request
from platform_common.settings_strict import enforce_production_invariants
from pydantic import BaseModel, Field

from .broadcaster import Broadcaster
from .consumer import Consumer, LocalBus
from .settings import Settings

configure_logging(service="notification-service")
logger = logging.getLogger("notification_service")


class NotificationIn(BaseModel):
    kind: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any]
    target_user_id: uuid.UUID | None = None


@dataclass
class AppState:
    settings: Settings
    broadcaster: Broadcaster
    consumer: Consumer


def _decode_secret(b64: str) -> bytes:
    pad = "=" * (-len(b64) % 4)
    return urlsafe_b64decode(b64 + pad)


def _mesh_secrets(settings: Settings) -> list[bytes]:
    out = [_decode_secret(settings.mesh_secret_b64)]
    if settings.mesh_secret_previous_b64:
        out.append(_decode_secret(settings.mesh_secret_previous_b64))
    return out


def _build_state(settings: Settings) -> AppState:
    """Sync constructor — does NOT start the consumer pump task. The
    lifespan owns starting it so the task runs on the right event loop."""
    enforce_production_invariants(settings)
    return AppState(
        settings=settings,
        broadcaster=Broadcaster(),
        consumer=LocalBus(),
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    state = _build_state(Settings())
    await state.consumer.start(state.broadcaster)
    app.state.platform = state  # type: ignore[attr-defined]
    try:
        yield
    finally:
        await state.consumer.stop()


def build_app(*, state: AppState | None = None) -> FastAPI:
    if state is None:
        the_lifespan = lifespan
    else:
        injected = state

        @asynccontextmanager
        async def the_lifespan(app: FastAPI) -> AsyncIterator[None]:
            # Start the consumer on the app's event loop, not the fixture's.
            await injected.consumer.start(injected.broadcaster)
            app.state.platform = injected  # type: ignore[attr-defined]
            try:
                yield
            finally:
                await injected.consumer.stop()

    app = FastAPI(title="notification-service", version="0.1.0", lifespan=the_lifespan)
    app.add_middleware(RequestLogMiddleware, service="notification-service")
    app.add_middleware(SecurityHeadersMiddleware, config=SecurityConfig())
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(TraceparentMiddleware)

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    async def ready(request: Request) -> dict[str, str | int]:
        s = request.app.state.platform
        return {"status": "ok", "subscribers": s.broadcaster.subscriber_count()}

    mount_metrics(app)

    @app.post("/notifications", status_code=202)
    async def enqueue(body: NotificationIn, request: Request):
        state = request.app.state.platform
        try:
            identity: MeshIdentity = verify(
                dict(request.headers),
                _mesh_secrets(state.settings),
                replay_window_sec=state.settings.mesh_replay_window_sec,
            )
        except MeshSignatureInvalid as e:
            return from_request(request, status=401, title="Mesh signature invalid", detail=str(e))
        event = {
            "kind": body.kind,
            "payload": body.payload,
            "target_user_id": str(body.target_user_id) if body.target_user_id else None,
            "from_sub": identity.sub,
        }
        await state.consumer.enqueue(event)
        return {"accepted": True, "subscribers": state.broadcaster.subscriber_count()}

    @app.websocket("/notifications/stream")
    async def stream(ws: WebSocket) -> None:
        """Subscribe to the broadcaster.

        Real ops gates this behind a query-string token verified against
        the keyring; the demo profile leaves it open so the chaos-theater
        can subscribe without provisioning.
        """
        await ws.accept()
        state = ws.app.state.platform
        sub = await state.broadcaster.register(ws)
        try:
            while True:
                event = await sub.queue.get()
                await ws.send_json(event)
        except WebSocketDisconnect:
            pass
        finally:
            await state.broadcaster.unregister(sub)

    return app


app = build_app()
