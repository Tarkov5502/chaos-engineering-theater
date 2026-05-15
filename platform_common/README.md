# platform-common

Shared building blocks for the cloud-native microservices platform.

Every service in this monorepo depends on this package. To keep services
loosely coupled despite that, the modules here are individually importable
and have minimal cross-dependencies.

## What's in here

| Module | Purpose |
|---|---|
| `platform_common.auth.keyring` | JWT keyring with `kid` rotation and trust window |
| `platform_common.auth.jwt_codec` | Thin wrapper around PyJWT for our token shape |
| `platform_common.auth.mesh` | HMAC inter-service request signing (`X-Platform-Mesh-Signature`) |
| `platform_common.http.security` | Security-headers middleware (HSTS, CSP, frame deny, etc.) |
| `platform_common.http.rate_limit` | Sliding-window rate limiter, Redis-backed with in-memory fallback |
| `platform_common.http.breaker` | Per-target circuit breaker (closed / half-open / open) |
| `platform_common.http.bulkhead` | Bounded concurrency pool to isolate one upstream from another |
| `platform_common.observability.correlation` | Correlation-ID middleware (`X-Platform-Correlation-Id`) |
| `platform_common.observability.telemetry` | Prometheus metrics registration helpers |
| `platform_common.problem` | RFC 7807 Problem Details responses |

## Install

```bash
# From a service's directory, install this as an editable workspace dep.
pip install -e ../../platform_common[dev]
```

## Test

```bash
cd platform_common
pytest
```
