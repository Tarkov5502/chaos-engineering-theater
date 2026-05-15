# CLAUDE.md — Working Agreement for This Repository

Read this before doing anything. Read `REBUILD_NOTES.md` next.

## The non-negotiables

1. **Clean-room rules** (see `REBUILD_NOTES.md` for the full version). Do not
   open, read, or reference any file under
   `C:\Users\sjeld\OneDrive\Documents\Claude\Projects\IT DevOps project\`
   except for:
   - `services/chaos-controller/**`
   - `frontend/chaos-theater/**`
   These two are clean Cowork-built artifacts. Everything else in that tree
   is tainted and off-limits.

2. **Architectural divergence is required, not optional.** This rebuild must
   be visibly different from the tainted tree in file layout, naming, and
   implementation patterns. The functional surface (service names, ports,
   API contracts the chaos-controller depends on) is the *only* thing that
   should match.

3. **No `Co-Authored-By` lines on commits.** This repository's commit history
   must reflect the author's own work. Authored-by remains the author; no
   AI co-author trailer.

## How this repo is laid out

```
chaos-engineering-theater/
├── REBUILD_NOTES.md            # IP audit trail. Read me.
├── CLAUDE.md                   # This file.
├── README.md                   # Public-facing project description.
├── platform_common/            # Shared library, importable by every service.
│   ├── pyproject.toml
│   └── src/platform_common/
│       ├── auth/               # JWT keyring, mesh signing (HMAC headers)
│       ├── http/               # security middleware, rate limit, breaker
│       └── observability/      # correlation, telemetry
├── services/
│   ├── api-gateway/            # routes, JWT verify, rate limit, breaker
│   ├── user-service/           # auth, JWT issuance, user CRUD
│   ├── task-service/           # tasks + projects + payment circuit
│   ├── notification-service/   # Service Bus consumer + WS broadcaster
│   └── chaos-controller/       # COPIED IN CLEAN. Do not modify here.
├── frontend/                   # chaos-theater UI. COPIED IN CLEAN.
├── infra/
│   ├── terraform/              # Azure infra (modules + envs + bootstrap)
│   ├── helm/                   # one chart per service
│   ├── kubernetes/             # raw manifests (namespaces, RBAC, etc.)
│   └── docker/                 # docker-compose for local dev
├── docs/
│   ├── architecture/
│   └── runbooks/
└── .github/workflows/          # CI / CD pipelines
```

### Why this layout is different from the tainted tree

- `platform_common/` is a real installable Python package (with `pyproject.toml`)
  instead of a handful of flat `_shared_*.py` files at the `services/` root.
- Services use `src/<service_name>/` layout (PEP 517 standard) instead of
  `app/`.
- Infra is grouped under `infra/` instead of being scattered at top level.
- `docker-compose.yml` lives under `infra/docker/` instead of the repo root.

These choices are intentional architectural divergence, not cosmetic. They
also happen to be more idiomatic modern Python.

## Conventions

### Python

- **Version**: 3.12+
- **Packaging**: `pyproject.toml` everywhere. PEP 621 metadata. `src/` layout.
- **Dependency declaration**: pin minor versions in `pyproject.toml`. No
  loose `*` deps. Lock files live per-service (`uv.lock` preferred but
  `requirements.lock` acceptable).
- **Type hints**: required on every public function. Use the new generic
  syntax (`list[str]`, not `List[str]`). `from __future__ import annotations`
  at the top of every module.
- **Settings**: Pydantic v2 + `pydantic-settings`. Each service has its own
  `Settings` class in `src/<service>/settings.py`.
- **Async**: `asyncio` + `httpx` (not `requests`), `asyncpg` (not psycopg
  unless we have a sync need), `redis.asyncio` (not the sync redis client).
- **Web framework**: FastAPI. Use `lifespan` context managers; do not use the
  deprecated `@app.on_event` decorators.
- **Errors**: raise `HTTPException` with explicit status codes; never return
  a tuple of `(content, status_code)`. Use `Problem Details` (RFC 7807)
  shape for non-trivial errors.

### Naming

- Modules use `snake_case`. Packages use `snake_case` (since they map to
  Python imports). Services use `kebab-case` (since they map to DNS).
- Internal HTTP headers (HMAC mesh signing, correlation IDs) use the
  prefix `X-Platform-` (e.g., `X-Platform-Mesh-Signature`,
  `X-Platform-Correlation-Id`). This prefix is one of the visible divergences
  from the tainted tree.
- JWT keyring: keys are identified by `kid` of the form `v<integer>` (e.g.,
  `v1`, `v2`). Rotation is monotone. Old `kid`s are removed from the trust
  list after the rotation window elapses.

### Testing

- `pytest` + `pytest-asyncio` (mode = `auto`). No `asyncio.run()` calls in tests.
- Coverage target: 70% line coverage per service; 90% for security-sensitive
  modules (auth, signing, rate limit).
- Test files live under `tests/` per service. Each service's `tests/` is its
  own pytest project (has its own `pytest.ini` / `pyproject.toml` config).
- Integration tests that hit a real Postgres or Redis are marked with
  `@pytest.mark.integration` and are skipped by default; the CI matrix
  spins them up explicitly.
- Mocking: prefer fakes (in-memory implementations) over `MagicMock` for
  anything stateful. The shared library exposes `InMemoryRateLimiter`,
  `InMemoryKeyStore`, etc. for that purpose.

### Terraform

- Provider `~> 4.0` for `azurerm`. Pin every provider in `versions.tf`.
- Module structure: every module has `main.tf`, `variables.tf`, `outputs.tf`,
  `versions.tf`. No "kitchen-sink" modules.
- State: remote backend in an Azure Storage Account, one container per
  environment, state-locking via the Storage Account's lease.
- Naming: resource names use `<resource-type>-<service-or-purpose>-<env>`
  (e.g., `aks-platform-dev`, `pg-tasks-prod`).

### Kubernetes / Helm

- One Helm chart per service. Chart names are `<service-name>` (e.g.,
  `api-gateway`). Helm 3 only.
- Every service deployment has: readiness probe, liveness probe, resource
  requests + limits, PDB, NetworkPolicy, ServiceAccount with minimal RBAC,
  HPA on CPU + custom metrics.
- Namespace: `platform`. (The chaos-controller and the platform live in the
  same namespace because the chaos-controller needs to observe and act on
  platform pods.)

## Commit policy

- Conventional Commits format (`feat:`, `fix:`, `chore:`, etc.).
- One logical change per commit. If you find yourself writing `and` in a
  commit message, split it.
- **No `Co-Authored-By` trailers**. This is the author's own work directed
  through their personal Claude account.
- Commit messages may reference the session date when useful (e.g.,
  `feat(platform-common): add JWT keyring with kid rotation (2026-05-14 session)`).

## When asked to do something

1. Read this file. Read `REBUILD_NOTES.md`.
2. If the request involves reading or copying anything from the tainted
   tree beyond what's permitted, **stop and ask the author**. Do not
   proactively expand the permitted-sources list.
3. If the request involves a new architectural pattern not yet in this repo,
   propose it as a brief written design (one or two paragraphs) and wait
   for the author's go-ahead before implementing.
4. Run the test suite after meaningful changes. Don't claim completion
   without green tests.

## Architecture at a glance

```
Internet ─► Azure Application Gateway / NGINX Ingress
                │
                ▼
        ┌───────────────┐
        │  api-gateway  │ ── verifies JWT, applies rate limit,
        │   (8000)      │    routes to internal services with
        └───────┬───────┘    HMAC mesh signature.
                │
       ┌────────┼────────┬─────────────────────┐
       ▼        ▼        ▼                     ▼
   user-svc  task-svc  notification-svc   chaos-controller
   (8001)    (8002)    (8003)             (8090)
       │        │        │                     │
       ▼        ▼        ▼                     │
   Postgres  Postgres  Service Bus             │
   + Redis   + Redis    Topic                  │
                                                ▼
                                    SSE to chaos-theater UI
```

The chaos-controller is the only service that emits via SSE; everything
else is HTTP/JSON or message-based.
