# Architecture Overview

This document is the entry point for anyone who wants to understand how the
platform is shaped and why it's shaped that way. Service-specific details
live next to the service code; this is the cross-cutting picture.

## Request flow

```
                          ┌──────────────┐
       browser ──TLS──►   │   NGINX      │ (Ingress controller, terminates TLS)
                          │   Ingress    │
                          └──────┬───────┘
                                 │ HTTP
                                 ▼
                          ┌──────────────┐
                          │ api-gateway  │
                          │   :8000      │   verifies JWT, rate-limits,
                          └──┬───┬───┬───┘   per-upstream breaker+bulkhead
                             │   │   │
        ┌────────────────────┘   │   └─────────────────────┐
        │ HMAC-signed            │ HMAC-signed             │
        ▼                        ▼                         ▼
 ┌─────────────┐         ┌─────────────┐          ┌──────────────────┐
 │ user-svc    │         │ task-svc    │          │ notification-svc │
 │  :8001      │         │  :8002      │          │  :8003           │
 └─────┬───────┘         └─────┬───────┘          └─────┬────────────┘
       │                       │                        │
       ▼                       ▼                        ▼
   Postgres                Postgres                Service Bus
   + Redis                 + Redis                 Topic
                                                        │
                                                        ▼
                                                   WebSocket fan-out
                                                   to subscribed clients
```

The chaos-controller sits inside the same namespace, behind the gateway too,
but it's special: it observes K8s events (with read-only RBAC) and writes
NetworkPolicies / pod-delete events when running in live mode.

## Trust boundaries

There are exactly two trust domains and two corresponding auth mechanisms:

| Boundary | Direction | Mechanism |
|---|---|---|
| External | client → gateway | Bearer JWT (RS256, asymmetric keyring, `kid` rotation) |
| Internal | gateway → service | HMAC mesh signature (`X-Platform-Mesh-Signature`) over a JSON identity blob, with a replay window |

The JWT never crosses the gateway. Once verified, identity propagates
internally via the cheaper HMAC scheme so downstream services don't need
JWKS lookups in the hot path.

The asymmetric edge / symmetric internal split is intentional:
- Edge needs asymmetric so verifiers can rotate keys independently of issuers.
- Internal traffic is east-west between trusted services in one namespace;
  symmetric HMAC is faster and rotates atomically via Key Vault.

## Resilience primitives

The chaos-theater exercises five primitives. Each is implemented in
`platform_common/` so every service can compose them.

| Primitive | What it does | Where it lives |
|---|---|---|
| JWT keyring | `kid`-based rotation with a trust window | `platform_common.auth.keyring` |
| Mesh signing | HMAC headers with replay window + rotation | `platform_common.auth.mesh` |
| Rate limit | Sliding-window, Redis-backed, in-memory fallback | `platform_common.http.rate_limit` |
| Circuit breaker | per-target state machine (closed/half-open/open) | `platform_common.http.breaker` |
| Bulkhead | bounded concurrency per upstream | `platform_common.http.bulkhead` |

The gateway holds the breakers and bulkheads. Services hold their own
breaker for whatever external dependency they care about (task-service
wraps the payment provider, for example).

## Observability

Every service emits:
- structured JSON logs to stdout (one line per event, auto-tagged with
  correlation id + W3C trace id + service name)
- Prometheus metrics on `/metrics`:
  - `platform_http_requests_total{service,route,method,status_class}`
  - `platform_http_request_duration_seconds_bucket{service,route,method}`
  - `platform_rate_limit_decisions_total{service,backend,outcome}`
  - `platform_breaker_transitions_total{service,target,from_state,to_state}`

Correlation IDs (`X-Platform-Correlation-Id`) propagate end-to-end; so do
W3C traceparents. Both are auto-injected into log lines.

Alerting rides on Prometheus rules in `infra/kubernetes/monitoring.yaml`:
multi-window SLO burn-rate on gateway error ratio, p99 latency, payment
replay-queue depth, pod-restart rate.

## Configuration

Configuration is environment-variable-only. Each service has a `Settings`
class (Pydantic v2 + pydantic-settings) with a prefix, an `.env` fallback
for local dev, and a `enforce_production_invariants` check that refuses
to start in `production` mode if any dev-only default is still in place.
Examples of invariants:
- mesh secret is not the literal `dev-mesh-secret`
- user-service has a Postgres DSN set
- api-gateway has a Redis URL set

Secrets come from Azure Key Vault via the Secrets Store CSI driver,
mirrored into K8s Secrets so `envFrom: secretKeyRef` works. The driver
auto-rotates every 5 minutes.

## Failure modes the chaos-theater validates

| Action | What the platform does |
|---|---|
| `kill_pod` | Readiness probe → endpoint removal → ReplicaSet rescheduling. Total impact ~6-10s. |
| `cpu_pressure` | HPA scales the deployment up; latency recovers as the new pods become Ready. |
| `network_partition` | Per-upstream breaker trips after 5 consecutive failures; clients see 503 fast-fail. |
| `expire_jwt` | Keyring rotates; clients holding the old `kid` get 401, refresh tokens get them a new pair. |
| `redis_failure` | Rate limiter falls back to per-replica in-memory mode; effective limit goes up by N (replica count) for the duration. |
| `db_failure` | Connection pool returns 503 with `Retry-After`. The read replica still serves GET traffic. |
| `third_party_outage` | task-service's payments breaker trips; charges go to the replay queue with their idempotency keys; the replay loop drains the queue when the upstream returns. |

The full list — 23 actions and 10 composed scenarios — is in
`services/chaos-controller/app/cluster.py`.

## Performance budget

- p99 request latency on the gateway: < 1s under sustained 600 req/min/IP
- HPA reaction: scale-up start within 15s of CPU > 70%
- Recovery from a single pod death: < 10s end-to-end
- Recovery from a node death: < 60s (cluster autoscaler provisioning included)

These numbers are baked into the Prometheus alert thresholds.
