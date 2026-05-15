# Cloud-Native Microservices Platform

A production-shaped microservices platform deployed on Azure Kubernetes
Service, provisioned with Terraform, served through Helm, and instrumented
with an interactive resilience demonstration — the **Chaos Theater** — that
triggers real failures and streams the recovery to the browser in real time.

This repository is the platform.

> Status: rebuild in progress. The Chaos Theater frontend and `chaos-controller`
> service are stable and copied in from prior clean work. The four
> supporting microservices (`api-gateway`, `user-service`, `task-service`,
> `notification-service`), the Terraform IaC, the Helm charts, and the K8s
> manifests are being rebuilt from scratch in this repository. See
> `REBUILD_NOTES.md` for context.

## What this demonstrates

- **Azure as a target platform**: AKS, ACR, PostgreSQL Flexible Server, Cache
  for Redis, Service Bus, Key Vault, Log Analytics — all provisioned and
  managed through Terraform.
- **Kubernetes patterns at production grade**: HPA, PDBs, NetworkPolicies,
  RBAC with minimum privilege, projected-volume secrets, cert-manager TLS
  rotation, NodeLocal DNSCache, image signing with Cosign.
- **Resilience engineering as first-class architecture**: per-upstream
  circuit breakers, bulkhead pools, sliding-window rate limiter with
  graceful in-memory fallback, idempotency-key replay queues, JWT keyring
  rotation with `kid`-based trust window.
- **Observability built in**: correlation IDs propagated end-to-end,
  Prometheus metrics, Grafana dashboards, Azure Container Insights.
- **The Chaos Theater**: an interactive web UI that triggers 23 chaos
  actions and 10 pre-composed scenarios against the platform, streams the
  recovery via Server-Sent Events, and narrates what's happening — both
  K8s-level events and user-visible service health.

## Architecture

```
Internet
   │
   ▼
NGINX Ingress (Azure Application Gateway with WAF in front, planned)
   │
   ▼
┌──────────────────┐
│   api-gateway    │ — JWT verify, rate limit (Redis sliding window),
│   (FastAPI)      │   per-upstream circuit breakers, bulkhead pools
└──────┬───────────┘
       │ HMAC-signed internal calls (X-Platform-Mesh-Signature)
       │
   ┌───┴────┬─────────────┬─────────────────┐
   ▼        ▼             ▼                 ▼
user-svc  task-svc  notification-svc  chaos-controller
   │        │             │                 │
   ▼        ▼             ▼                 ▼
 Postgres  Postgres   Service Bus      SSE to /stream → browser
 + Redis   + Redis     Topic            (the Chaos Theater UI)
```

Every service is independently deployable, has its own Helm chart, its
own resource limits, its own ServiceAccount, its own NetworkPolicy, and
its own probes.

## Repository layout

See `CLAUDE.md` for the full map.

| Path | What lives there |
|---|---|
| `platform_common/` | Shared library: JWT keyring, mesh signing, rate limit, breaker, correlation, security headers. Installed as `pip install -e .` into each service. |
| `services/<name>/` | Each microservice. `src/` layout, own `pyproject.toml`, own `tests/`. |
| `frontend/` | The Chaos Theater UI (vanilla HTML/CSS/JS, no build step). |
| `infra/terraform/` | Modules + `dev`/`prod` environments + bootstrap. |
| `infra/helm/` | One chart per service. |
| `infra/kubernetes/` | Namespaces, RBAC, NetworkPolicies, monitoring, ingress. |
| `infra/docker/` | `docker-compose.yml` for local end-to-end. |
| `docs/architecture/` | The deep-dive docs (why each pattern, how each pattern interacts with the rest). |
| `docs/runbooks/` | Operations: deploy, rotate keys, run chaos scenarios. |

## Running it locally

```bash
# Bring up Postgres, Redis, an emulator for Service Bus, and all four services.
docker compose -f infra/docker/docker-compose.yml up --build

# In another terminal, open the Chaos Theater:
#   http://localhost:8000/chaos-theater/
```

Local mode runs the chaos-controller in `mock` cluster mode, so the chaos
actions don't actually break the docker-compose stack — they simulate
recovery timings against the same service shapes the platform actually
exposes.

## Running it on AKS

See `docs/runbooks/deploy.md` (in progress).

## License

MIT (see `LICENSE` once added).
