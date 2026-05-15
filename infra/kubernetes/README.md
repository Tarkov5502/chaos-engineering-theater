# K8s Base Manifests

Cluster-wide manifests that aren't owned by any single service chart.
Apply order matters — these go in before the service Helm charts.

| File | Purpose |
|---|---|
| `namespaces.yaml` | `platform` + `monitoring` namespaces with Pod Security Standards labels; default-deny NetworkPolicy in `platform`. |
| `ingress.yaml` | Single ingress fronting the gateway; TLS via cert-manager. |
| `cert-issuer.yaml` | cert-manager `ClusterIssuer` (Let's Encrypt DNS-01 via Azure DNS). |
| `external-secrets.yaml` | `SecretProviderClass` entries that bridge Azure Key Vault into K8s Secrets via the CSI driver. |
| `monitoring.yaml` | Prometheus `ServiceMonitor` + `PrometheusRule` (multi-window SLO burn-rate alerts). |

## Apply order

```bash
# 1. Namespaces + base policy
kubectl apply -f namespaces.yaml

# 2. cert-manager (installed via its own chart) + the cluster issuer
kubectl apply -f cert-issuer.yaml

# 3. Secrets Store CSI driver (installed separately) + the SecretProviderClass
kubectl apply -f external-secrets.yaml

# 4. Helm charts (in ../helm/)
helm upgrade --install user-service ../helm/user-service -n platform
helm upgrade --install api-gateway ../helm/api-gateway -n platform
helm upgrade --install task-service ../helm/task-service -n platform
helm upgrade --install notification-service ../helm/notification-service -n platform
helm upgrade --install chaos-controller ../helm/chaos-controller -n platform

# 5. Ingress + monitoring
kubectl apply -f ingress.yaml
kubectl apply -f monitoring.yaml
```

The CI workflow `.github/workflows/deploy.yml` does all of this in order.

## Pod Security Standards

The `platform` namespace enforces the **restricted** profile:
- No `runAsUser: 0`
- No host network / PID / IPC
- `allowPrivilegeEscalation: false`
- All capabilities dropped
- `seccompProfile: RuntimeDefault`

Every service chart's container spec respects this. If a future change
accidentally violates one of the rules, admission rejects the deploy
with a clear error referencing the specific violation.

## NetworkPolicy

The default `deny-all` policy in `platform` is the safety net.
Each service chart opens only the specific traffic it needs. Result: a
misconfigured chart cannot accidentally accept ingress from somewhere it
shouldn't — the policy denies until something explicitly allows it.
