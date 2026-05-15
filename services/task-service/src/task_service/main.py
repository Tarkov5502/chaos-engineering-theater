"""task-service entry point."""
from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator

import httpx
from fastapi import Depends, FastAPI, Request

from platform_common.http.breaker import CircuitBreaker
from platform_common.http.request_log import RequestLogMiddleware
from platform_common.http.security import SecurityConfig, SecurityHeadersMiddleware
from platform_common.observability.correlation import CorrelationIdMiddleware
from platform_common.observability.logging import configure as configure_logging
from platform_common.observability.telemetry import mount as mount_metrics
from platform_common.observability.traceparent import TraceparentMiddleware
from platform_common.problem import from_request
from platform_common.settings_strict import enforce_production_invariants

from .mesh_dep import CallerContext, _MeshHalt, require_mesh
from .models import (
    ChargeRequest,
    ChargeResult,
    TaskCreate,
    TaskPublic,
    TaskStatus,
    TaskUpdate,
)
from .payments import PaymentGateway, replay_loop
from .repo import InMemoryTaskRepo, NotOwner, TaskNotFound, TaskRepo
from .settings import Settings

configure_logging(service="task-service")
logger = logging.getLogger("task_service")


@dataclass
class AppState:
    settings: Settings
    repo: TaskRepo
    http: httpx.AsyncClient
    payments: PaymentGateway


async def _build_state(settings: Settings) -> AppState:
    enforce_production_invariants(settings)
    http = httpx.AsyncClient()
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


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    state = await _build_state(Settings())
    app.state.platform = state  # type: ignore[attr-defined]
    replay_task = asyncio.create_task(replay_loop(state.payments))
    try:
        yield
    finally:
        replay_task.cancel()
        try:
            await replay_task
        except asyncio.CancelledError:
            pass
        await state.http.aclose()


def build_app(*, state: AppState | None = None) -> FastAPI:
    if state is None:
        the_lifespan = lifespan
    else:
        @asynccontextmanager
        async def the_lifespan(app: FastAPI) -> AsyncIterator[None]:
            app.state.platform = state  # type: ignore[attr-defined]
            yield

    app = FastAPI(title="task-service", version="0.1.0", lifespan=the_lifespan)
    app.add_middleware(RequestLogMiddleware, service="task-service")
    app.add_middleware(SecurityHeadersMiddleware, config=SecurityConfig())
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(TraceparentMiddleware)

    # ── Open endpoints (probe targets) ──────────────────────────────────
    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    async def ready(request: Request) -> dict[str, str | int]:
        s = request.app.state.platform
        return {"status": "ok", "payment_queue": s.payments.queue_depth()}

    mount_metrics(app)

    # ── Mesh-protected endpoints ────────────────────────────────────────
    @app.exception_handler(_MeshHalt)
    async def _mesh_halt_handler(_request: Request, exc: _MeshHalt):  # type: ignore[no-untyped-def]
        return exc.response

    @app.get("/tasks", response_model=list[TaskPublic])
    async def list_tasks(request: Request, caller: CallerContext = Depends(require_mesh)):
        state = request.app.state.platform
        records = await state.repo.list(owner_id=caller.user_id)
        return [TaskPublic(**vars(r)) for r in records]

    @app.post("/tasks", response_model=TaskPublic, status_code=201)
    async def create_task(
        body: TaskCreate, request: Request, caller: CallerContext = Depends(require_mesh)
    ):
        state = request.app.state.platform
        record = await state.repo.create(
            owner_id=caller.user_id, title=body.title, description=body.description
        )
        return TaskPublic(**vars(record))

    @app.get("/tasks/{task_id}", response_model=TaskPublic)
    async def get_task(task_id: uuid.UUID, request: Request, caller: CallerContext = Depends(require_mesh)):
        state = request.app.state.platform
        try:
            record = await state.repo.get(task_id=task_id, owner_id=caller.user_id)
        except TaskNotFound:
            return from_request(request, status=404, title="Task not found")
        except NotOwner:
            return from_request(request, status=403, title="Not your task")
        return TaskPublic(**vars(record))

    @app.patch("/tasks/{task_id}", response_model=TaskPublic)
    async def update_task(
        task_id: uuid.UUID,
        body: TaskUpdate,
        request: Request,
        caller: CallerContext = Depends(require_mesh),
    ):
        state = request.app.state.platform
        try:
            record = await state.repo.update(
                task_id=task_id,
                owner_id=caller.user_id,
                title=body.title,
                description=body.description,
                status=body.status,
            )
        except TaskNotFound:
            return from_request(request, status=404, title="Task not found")
        except NotOwner:
            return from_request(request, status=403, title="Not your task")
        return TaskPublic(**vars(record))

    @app.delete("/tasks/{task_id}", status_code=204)
    async def delete_task(task_id: uuid.UUID, request: Request, caller: CallerContext = Depends(require_mesh)):
        state = request.app.state.platform
        try:
            await state.repo.delete(task_id=task_id, owner_id=caller.user_id)
        except TaskNotFound:
            return from_request(request, status=404, title="Task not found")
        except NotOwner:
            return from_request(request, status=403, title="Not your task")
        return Response_no_body()

    @app.post("/projects/charge", response_model=ChargeResult)
    async def charge(
        body: ChargeRequest, request: Request, caller: CallerContext = Depends(require_mesh)
    ):
        state = request.app.state.platform
        return await state.payments.charge(body)

    return app


def Response_no_body():  # noqa: N802 — explicit factory keeps the handler signature tidy
    from fastapi.responses import Response
    return Response(status_code=204)


app = build_app()
