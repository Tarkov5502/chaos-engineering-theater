# Security Architecture

## Threat model

The platform is multi-tenant in the sense that it serves arbitrary end users
via the gateway. The threat actors we explicitly defend against:

| Actor | What they want | Primary controls |
|---|---|---|
| Unauthenticated external | account takeover, data exfiltration | TLS at ingress, JWT verification at gateway, rate limit per IP, body-size cap, security headers |
| Authenticated external (compromised account) | privilege escalation, data exfiltration | scope checks per endpoint, per-sub rate limit (planned), refresh-token rotation on use, JWT keyring rotation |
| Compromised internal pod | lateral movement | NetworkPolicy default-deny, HMAC mesh signature on every internal call, Pod Security Standards "restricted", non-root containers with read-only root FS |
| Stolen registry credentials | inject malicious image | Cosign keyless signature verified at deploy time, signature must trace back to `image-build.yml` in this very repo |
| Stolen CI credentials | infra exfil / destroy | Terraform plan-on-PR with required approval gate before apply, separate `*-apply` GitHub environment with manual sign-off for prod |

## Defence-in-depth layers

1. **Edge** — NGINX Ingress: TLS termination via cert-manager + Let's Encrypt
   DNS-01, HSTS preload, `X-Content-Type-Options`, body-size cap (1 MiB).
2. **Gateway** — `platform_common.http.security` adds CSP, frame-deny, COOP;
   `auth_dep.verify_bearer` rejects malformed / expired / wrong-kid tokens
   with Problem Details; per-IP sliding window rate limit.
3. **Mesh** — every internal call carries an HMAC-signed identity header
   with a timestamp; verifiers reject signatures outside a 60-second window.
4. **Pod** — Pod Security Standards "restricted" enforced at namespace
   admission. No root, no privilege escalation, all capabilities dropped,
   `seccompProfile: RuntimeDefault`, read-only root filesystem.
5. **Network** — default-deny `NetworkPolicy` in `platform` namespace.
   Each service chart opens only the specific ingress / egress it needs.
6. **Identity** — Workload Identity federation from K8s ServiceAccount to
   Azure AD; Key Vault Secrets User role granted only to the federated
   identity. No SAS keys, no shared connection strings on disk.
7. **Supply chain** — every image is signed with Cosign keyless (Fulcio +
   Rekor); deploy workflow refuses unsigned images. Trivy scans both
   filesystem (CI) and built images (image-build). Dependabot raises PRs
   for outdated dependencies weekly. SBOM and build provenance attached to
   every image via `docker/build-push-action`.

## Secret management

| Secret | Source of truth | Distribution |
|---|---|---|
| JWT signing key | Azure Key Vault (per env) | user-service loads on boot, rotates on `/auth/rotate-keys` |
| Mesh HMAC secret | Azure Key Vault (per env) | mounted via CSI driver, rotated every 5 min |
| Postgres DSN | Azure Key Vault (per env) | mounted via CSI driver |
| Service Bus connection | Azure Key Vault (per env) | mounted via CSI driver |
| ACR pull credentials | AAD (kubelet identity) | AcrPull role assignment, no static creds |
| GitHub Actions auth | OIDC → workload identity | no PATs / secrets in Actions for Azure auth |

## Strict-mode invariants

`platform_common.settings_strict.enforce_production_invariants` runs in each
service's lifespan startup. If the service's `environment` is `production`
and any of the following is true, startup fails with a clear error:

- `mesh_secret_b64` is the literal dev default
- `postgres_dsn` is empty (services that need it)
- `redis_url` is empty (gateway)
- `jwks_url` is empty or non-http (gateway)
- `keyring_keyvault_uri` is empty (user-service)

Better to refuse to start than to serve production traffic with a known-weak
default.

## What's NOT in scope

For honesty:
- Per-token (not just per-IP) rate limiting is on the backlog. The current
  implementation is per-client-IP only.
- The chaos-controller's `LiveCluster` class is a scaffold; the K8s event
  watcher and Prometheus poller are stubbed. Mock mode is the default.
- No WAF in front of the ingress yet. Azure Application Gateway with WAF
  is referenced in the original design and is the obvious next addition.
- No service mesh (Istio / Linkerd). Mesh signing covers the identity-
  propagation use case; if we ever want mTLS between pods, Linkerd is the
  default add-on.
