# Rebuild Notes — Clean-Room Provenance

> This document is the audit trail for the rebuild of the underlying
> microservices platform that supports the Chaos Theater demo. It exists so
> that if anyone ever questions whether this codebase derives from a prior
> tainted source, the answer is documented, specific, and defensible.

## Why this rebuild exists

A prior version of a similar platform was generated using an employer-internal
AI tool ("CodePuppy") on 2026-05-13 (morning, at Walmart). The author later
performed audit-fix edits on that code in personal-Claude Cowork sessions on
the same day. The result was a derivative work whose provenance was mixed and
whose commercial / portfolio defensibility was compromised.

The Chaos Theater feature itself (the `chaos-controller` service, its tests,
the chaos-theater frontend, and the chaos-controller K8s manifests) was
**conceived and built entirely in personal-Claude Cowork sessions on the
evening of 2026-05-13**. That work is clean. The underlying platform it
demonstrates against was not.

This rebuild produces a clean, standalone replacement for the underlying
platform so that the entire portfolio repository can be the author's own
work with no derivation from the prior tainted source.

## Clean-room methodology

The rebuild follows a strict clean-room posture:

1. **The rebuild author (Claude Sonnet 4.6, running in the author's personal
   Claude Code account) does not open, read, or reference any file from the
   prior tainted source tree during the rebuild.** The tainted tree lives at
   `C:\Users\sjeld\OneDrive\Documents\Claude\Projects\IT DevOps project\`
   and is off-limits except for the files explicitly listed under
   "Permitted source materials" below.

2. **The new repository is initialised from an empty directory with a fresh
   Git history.** No file is copied from the tainted tree (with the explicit
   exceptions in "Permitted source materials"). No commit history is migrated.

3. **API contracts are treated as functional specifications, not creative
   expression.** Knowing that the platform exposes a service named
   `user-service` on port `8001` that issues JWTs is a fact about how the
   chaos-controller and frontend behave — not creative expression owned by
   the prior tool. This is consistent with US copyright law (functional
   specifications, interfaces, and protocol shapes are uncopyrightable —
   see *Google v. Oracle*, 593 U.S. 1 (2021)).

4. **Every implementation decision, naming convention, file organisation, and
   library choice in this rebuild is made fresh by the rebuild author from
   the spec, not from any prior implementation.**

## Permitted source materials

The rebuild author may read **only** the following clean sources to derive
the functional specification:

| Source | Why it is clean | Use |
|---|---|---|
| `services/chaos-controller/app/*.py` (in the tainted tree) | Built 2026-05-13 evening in personal-Claude Cowork session | Extract service names, ports, contract shapes |
| `frontend/chaos-theater/index.html` (in the tainted tree) | Built 2026-05-13 evening in personal-Claude Cowork session | Frontend's expected API contract |
| The author's verbal direction in this and future personal-Claude sessions | Author's own creative direction | All architectural and implementation choices |
| Public documentation of Azure, Kubernetes, Terraform, FastAPI, Pydantic, Redis, PostgreSQL, etc. | Public domain reference material | Library APIs, idiomatic patterns |

The rebuild author **does not** read, under any circumstance during this
rebuild:

- Any file under `services/api-gateway/` in the tainted tree
- Any file under `services/user-service/` in the tainted tree
- Any file under `services/task-service/` in the tainted tree
- Any file under `services/notification-service/` in the tainted tree
- Any `_shared_*.py` file at the `services/` level in the tainted tree
- Anything under `terraform/`, `helm/`, `kubernetes/` (except chaos-controller
  manifests if any) in the tainted tree
- Anything under `.github/workflows/` in the tainted tree
- Anything under `docs/` in the tainted tree
- The tainted tree's `README.md`, `docker-compose.yml`, or any top-level
  configuration files

## Functional specification (extracted from clean sources only)

The new platform exposes four HTTP services on the following ports, because
the clean `chaos-controller/app/config.py` probes them:

```
api-gateway:8000
user-service:8001
task-service:8002
notification-service:8003
```

The clean `chaos-controller/app/cluster.py` references the following
capabilities of those services in its narration text (which describes what
the controller expects the system to do during chaos events). These are
treated as functional requirements:

- **api-gateway**: JWT verification (keyring with `kid` rotation); per-upstream
  circuit breakers (closed / half-open / open); bulkhead connection pools per
  upstream; sliding-window rate limiter (Redis-backed with in-memory fallback);
  prefix-based auth exemption.
- **user-service**: JWT issuance with keyring rotation (current `kid` rotates,
  old `kid` removed from trust list); refresh-token endpoint; PostgreSQL-backed
  user storage; HMAC-signed identity headers for inter-service calls.
- **task-service**: task and project CRUD; PostgreSQL primary with read
  replica fallback; Redis cache; circuit breaker around an external payment
  provider; idempotency-key replay queue.
- **notification-service**: Service Bus message consumer; WebSocket fan-out
  to connected clients; HMAC identity header verification.

Cross-cutting requirements (also extracted from clean narration):
HPA, PDBs, NetworkPolicies, readiness / liveness probes, projected-volume
secrets, cert-manager for TLS rotation, NodeLocal DNSCache, security headers,
correlation IDs propagated end-to-end.

## What gets migrated as-is (clean) vs. rebuilt (tainted)

| Component | Source status | Action |
|---|---|---|
| `chaos-controller` service code | Clean (Cowork) | Copy into new repo |
| `chaos-theater` frontend | Clean (Cowork) | Copy into new repo |
| `chaos-controller` K8s manifests (if any in tainted tree) | Clean (Cowork) | Re-derive from chaos-controller code; do not copy from tainted tree |
| `api-gateway`, `user-service`, `task-service`, `notification-service` | Tainted | Rebuild from spec in this document |
| Shared identity-signing / JWT-keyring / security-headers modules | Tainted | Rebuild from spec in this document |
| Terraform IaC | Tainted | Rebuild from spec |
| Helm charts | Tainted | Rebuild from spec |
| K8s manifests (namespaces, RBAC, ingress, monitoring, etc.) | Tainted | Rebuild from spec |
| CI workflows | Tainted | Rebuild from spec |
| Top-level docs | Tainted | Rewrite from spec |

## Audit checkpoints

Every commit on the `main` branch of this repository is authored under the
rebuild author's personal Claude Code account. The full session transcripts
that produced this codebase are retained by Anthropic under standard product
data retention. The first commit in this repository's history is the initial
scaffold from this document forward.

## If you are auditing this

If you are reviewing the IP provenance of this codebase:

1. Compare any file you suspect with the corresponding file in the tainted
   tree (`IT DevOps project`). They should be structurally different in
   file layout, naming, and implementation patterns. The functional surface
   (API endpoints, service names, ports) is the only commonality, and that
   is a functional spec, not creative expression.
2. Check the Git log. Every commit message will reference the personal-Claude
   session it was produced in.
3. Check this document's "Permitted source materials" list. The rebuild
   author was constrained to that list throughout.

---

Document version: 1.0
Initial rebuild session: 2026-05-14, personal Claude Code account
