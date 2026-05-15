# Runbook: Deploy

The CI pipeline does this automatically. This document covers the manual
path for emergencies / first-time setup / on-call work.

## First-time setup (per environment)

### 1. Bootstrap remote state

```bash
cd infra/terraform/bootstrap
terraform init
terraform apply -auto-approve
```

Capture the outputs (`storage_account_name`, `ci_identity_client_id`).

### 2. Configure GitHub OIDC federation

```bash
# In Azure CLI:
az ad app federated-credential create \
  --id "$CI_APP_OBJECT_ID" \
  --parameters '{
    "name": "github-main",
    "issuer": "https://token.actions.githubusercontent.com",
    "subject": "repo:Tarkov5502/chaos-engineering-theater:ref:refs/heads/main",
    "audiences": ["api://AzureADTokenExchange"]
  }'

# In GitHub:
gh secret set AZURE_CLIENT_ID --body "<ci_identity_client_id>"
gh secret set AZURE_TENANT_ID --body "$AZURE_TENANT_ID"
gh secret set AZURE_SUBSCRIPTION_ID --body "$AZURE_SUBSCRIPTION_ID"
```

### 3. Apply the environment's Terraform

```bash
cd infra/terraform/environments/dev
# Paste the bootstrap outputs into backend.tf and:
terraform init
terraform plan -out=tfplan
terraform apply tfplan
```

This creates the resource group, VNet, AKS cluster, ACR, Postgres, Redis,
Service Bus, Key Vault, and workload identity in ~25 minutes.

### 4. Install platform-level K8s components

```bash
az aks get-credentials --resource-group rg-platform-dev-eus --name aks-platform-dev

# Pod Security Standards labels go on the namespaces.
kubectl apply -f infra/kubernetes/namespaces.yaml

# cert-manager (chart) + the ClusterIssuer
helm repo add jetstack https://charts.jetstack.io
helm upgrade --install cert-manager jetstack/cert-manager \
  --namespace cert-manager --create-namespace \
  --set crds.enabled=true
kubectl apply -f infra/kubernetes/cert-issuer.yaml

# Secrets Store CSI driver + Azure provider
helm repo add secrets-store-csi-driver https://kubernetes-sigs.github.io/secrets-store-csi-driver/charts
helm upgrade --install csi-secrets-store secrets-store-csi-driver/secrets-store-csi-driver \
  --namespace kube-system --set syncSecret.enabled=true
helm repo add csi-secrets-store-provider-azure https://azure.github.io/secrets-store-csi-driver-provider-azure/charts
helm upgrade --install csi-secrets-store-provider-azure csi-secrets-store-provider-azure/csi-secrets-store-provider-azure \
  --namespace kube-system

kubectl apply -f infra/kubernetes/external-secrets.yaml

# Ingress controller
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx \
  --namespace ingress-nginx --create-namespace \
  --set controller.service.type=LoadBalancer
kubectl apply -f infra/kubernetes/ingress.yaml

# Prometheus stack
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm upgrade --install kube-prometheus prometheus-community/kube-prometheus-stack \
  --namespace monitoring --create-namespace
kubectl apply -f infra/kubernetes/monitoring.yaml
```

### 5. Deploy the services

```bash
for svc in user-service api-gateway task-service notification-service chaos-controller; do
  helm dependency update infra/helm/$svc
  helm upgrade --install $svc infra/helm/$svc \
    --namespace platform \
    --create-namespace \
    --set image.tag=$(git rev-parse --short=12 HEAD) \
    --wait \
    --atomic
done
```

## Normal CI deploy path

1. Push to `main`.
2. `ci.yml` runs lint + tests + scans. Must be green.
3. `image-build.yml` builds each service image, pushes to ACR, signs with
   Cosign keyless, attaches SBOM + provenance.
4. `service-deploy.yml` fires on image-build completion. It:
   - logs into AKS,
   - cosign-verifies the image signature (must trace back to this repo's
     image-build workflow),
   - `helm upgrade --atomic --wait` with the new image tag.
5. `infra-deploy.yml` plans on every PR touching `infra/terraform/`,
   comments the plan on the PR, applies on merge to `main` for dev.
6. Production apply is `workflow_dispatch` only — a human approves.

## Manual single-service rollout

```bash
gh workflow run service-deploy.yml \
  -f environment=dev \
  -f service=api-gateway \
  -f tag=abcdef123456
```

## Rollback

```bash
helm rollback api-gateway -n platform   # to the previous release
# Or:
helm history api-gateway -n platform    # pick a specific revision
helm rollback api-gateway 12 -n platform
```

The Helm release history is the source of truth. We don't keep image
SHAs anywhere else — if a rollback is needed, `helm history` gives the
authoritative list of what was deployed and when.

## Verifying

```bash
kubectl get pods -n platform -w
kubectl get hpa -n platform
kubectl logs -n platform deploy/api-gateway --tail=50 -f
curl https://api.platform.example.com/health/live
```

## When something goes wrong

- Pod fails the readiness probe → check `kubectl describe pod` for
  events, then logs. Most often: `Settings` failed `enforce_production_invariants`.
- Helm `--atomic` rollback fired → the previous revision is live. Look at
  the new revision's events (`helm upgrade --debug --dry-run` to see what
  it would have shipped).
- 401s spike → user-service rotated keys and the gateway hasn't refreshed
  JWKS. Force-refresh: `kubectl rollout restart deploy/api-gateway -n platform`.
- 429s spike → check `platform_rate_limit_decisions_total{outcome="denied"}`
  by `backend`. If `backend=memory`, Redis is down (see chaos scenario
  `redis_failure`).
