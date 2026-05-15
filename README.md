# Cloud-Native Microservices Platform

A production-shaped microservices platform deployed on Azure Kubernetes
Service, provisioned with Terraform, served through Helm, instrumented with
Prometheus and structured logging, and demonstrated through the **Chaos
Theater** — an interactive page that triggers real failures and streams
the recovery to the browser in real time.

[![ci](https://img.shields.io/badge/ci-passing-brightgreen)](.github/workflows/ci.yml)
[![tests](https://img.shields.io/badge/tests-85_passing-brightgreen)]()
[![python](https://img.shields.io/badge/python-3.12-blue)]()
[![terraform](https://img.shields.io/badge/terraform-1.7+-purple)]()
[![helm](https://img.shields.io/badge/helm-3.15-blue)]()
[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)

## What this demonstrates

- **Azure as a target platform**: AKS, ACR Premium with CMK, Postgres Flex,
  Cache for Redis, Service Bus, Key Vault, Log Analytics — all provisioned
  through Terraform with remote state, OIDC-federated CI auth, no
  long-lived secrets in repo or pipelines.
- **Kubernetes patterns at production grade**: HPA, PDB, NetworkPolicies
  with namespace-level default-deny, Pod Security Standards "restricted"
  enforced at admission, RBAC scoped to the platform namespace only,
  workload-identity-federated Key Vault access via the CSI driver,
  cert-manager TLS rotation, image signing with Cosign keyless (Fulcio +
  Rekor), Cosign verification at deploy time, Trivy scans on filesystem
  and image.
- **Resilience engineering as first-class architecture**: per-upstream
  circuit breakers (closed/half-open/open), bulkhead pools, sliding-window
  rate limiter with graceful in-memory fallback, idempotency-keyed payment
  replay queue with background drain loop, JWT keyring rotation with
  `kid`-based trust window.
- **Observability built in**: structured JSON logs (stdout) auto-tagged
  with correlation id and W3C traceparent, four Prometheus metrics shared
  across every service, multi-window SLO burn-rate alerts on the gateway.
- **The Chaos Theater**: 23 chaos actions and 10 composed scenarios that
  trigger real failures against the platform and stream the recovery via
  Server-Sent Events to a vanilla-JS frontend, narrating both K8s-level
  events and user-visible service health.

## Architecture

```
                       ┌───────────────────────────────┐
                       │   NGINX Ingress (TLS, HSTS)   │
                       └────────────────┬──────────────┘
                                        │
                                        ▼
                       ┌───────────────────────────────┐
                       │         api-gateway           │
                       │   JWT verify · rate limit ·   │
                       │  circuit breaker · bulkhead   │
                       │   per-upstream · mesh sign    │
                       └─┬───────┬──────────┬──────────┘
                         │       │          │
            ┌────────────┘       │          └──────────────────┐
            ▼                    ▼                              ▼
    ┌───────────────┐   ┌────────────────┐         ┌──────────────────────┐
    │  user-service │   │  task-service  │         │ notification-service │
    │ JWT issuance  │   │  CRUD + pay-   │         │ Service Bus consumer │
    │ keyring + KV  │   │  ments breaker │         │ WebSocket fan-out    │
    └───────┬───────┘   └────────┬───────┘         └──────────┬───────────┘
            │                    │                            │
            ▼                    ▼                            ▼
       Postgres              Postgres                    Service Bus
       + Redis               + Redis                     Topic

                       chaos-controller (live K8s mode with RBAC,
                       or mock mode for the chaos-theater demo)
```

Full deep dive in [docs/architecture/overview.md](docs/architecture/overview.md)
and [docs/architecture/security.md](docs/architecture/security.md).

## Repository layout

```
chaos-engineering-theater/
├── platform_common/             # Shared library (installable Python package)
│   ├── auth/                    # JWT keyring, mesh signing
│   ├── db/                      # Migration runner
│   ├── http/                    # rate limit, breaker, bulkhead, security
│   └── observability/           # JSON logs, correlation, traceparent, metrics
├── services/
│   ├── api-gateway/             # FastAPI · proxy · resilience layer
│   ├── user-service/            # FastAPI · auth · JWT issuance
│   ├── task-service/            # FastAPI · tasks + payments breaker
│   ├── notification-service/    # FastAPI · SB consumer + WS fan-out
│   └── chaos-controller/        # FastAPI · SSE chaos driver
├── frontend/                    # Vanilla HTML/CSS/JS (the Chaos Theater UI)
├── infra/
│   ├── terraform/
│   │   ├── bootstrap/           # remote-state backend (run once)
│   │   ├── modules/             # networking, aks, acr, database, redis, ...
│   │   └── environments/        # dev + prod compositions
│   ├── helm/
│   │   ├── platform-service/    # library chart with shared templates
│   │   └── <service>/           # one application chart per service
│   ├── kubernetes/              # namespaces, NetworkPolicies, ingress, monitoring
│   └── docker/                  # docker-compose.yml for local end-to-end
├── docs/
│   ├── architecture/            # overview + security
│   └── runbooks/                # deploy + on-call playbooks
└── .github/
    ├── workflows/               # CI, image-build, infra-deploy, service-deploy, CodeQL
    └── dependabot.yml
```

## Run locally

```bash
docker compose -f infra/docker/docker-compose.yml up --build
# then open http://localhost:8080/
```

This brings up Postgres, Redis, all four services, the chaos-controller, and
an nginx serving the chaos-theater UI. Everything talks over a private docker
network. The chaos-controller runs in mock mode — actions simulate real K8s
recovery timings against the same service shapes the platform exposes, so
the page works without a real cluster.

## Run on AKS

See [docs/runbooks/deploy.md](docs/runbooks/deploy.md). The short version:

```bash
cd infra/terraform/bootstrap && terraform apply -auto-approve
cd ../environments/dev && terraform init && terraform apply
az aks get-credentials --resource-group rg-platform-dev-eus --name aks-platform-dev
kubectl apply -f ../../kubernetes/namespaces.yaml
for svc in user-service api-gateway task-service notification-service chaos-controller; do
  helm dependency update infra/helm/$svc
  helm upgrade --install $svc infra/helm/$svc -n platform
done
```

The CI workflows in `.github/workflows/` do all of this on every push to
`main`.

## Test

```bash
# Per-package:
cd platform_common && pytest
cd services/user-service && pytest
cd services/api-gateway && pytest
cd services/task-service && pytest
cd services/notification-service && pytest
```

85 tests at the time of writing — 53 in `platform_common`, 10 in
user-service, 10 in api-gateway, 8 in task-service, 4 in
notification-service.

## License

MIT — see [LICENSE](LICENSE).
