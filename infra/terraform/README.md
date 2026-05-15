# Terraform IaC

Azure infrastructure for the platform. Two environments (`dev`, `prod`) share
the same module set; the differences live in their respective `main.tf`.

## Layout

```
terraform/
├── bootstrap/                # remote-state backend + CI identity (run once)
├── modules/
│   ├── networking/           # VNet + subnets + NSG
│   ├── aks/                  # AKS + node pools + workload identity
│   ├── acr/                  # Premium ACR with CMK encryption
│   ├── database/             # Postgres Flexible Server + DBs + KV-stored DSNs
│   ├── redis/                # Cache for Redis + private endpoint
│   ├── servicebus/           # SB namespace + notifications topic + sub
│   ├── keyvault/             # Key Vault + workload identity + federation
│   └── monitoring/           # Log Analytics workspace + Container Insights
└── environments/
    ├── dev/
    └── prod/
```

## First-time apply

```bash
# 1. Bootstrap the remote-state storage account (uses local state).
cd bootstrap
terraform init
terraform apply -auto-approve

# Capture the outputs (storage_account_name, ci_identity_client_id).

# 2. Configure GitHub OIDC → ci_identity federation:
#    gh secret set AZURE_CLIENT_ID --body "<ci_identity_client_id>"
#    gh secret set AZURE_TENANT_ID --body "<tenant_id>"
#    gh secret set AZURE_SUBSCRIPTION_ID --body "<sub_id>"

# 3. Bring up dev.
cd ../environments/dev
# Paste the bootstrap outputs into backend.tf, then:
terraform init
terraform plan -out=tfplan
terraform apply tfplan
```

## Cost

Rough monthly steady-state per environment:

| Environment | Floor | At moderate load |
|---|---|---|
| dev | ~$140 | ~$200 |
| prod | ~$650 | ~$1,200 |

Dev runs Burstable Postgres, Basic Redis, Standard Service Bus on a small
AKS app pool. Production upgrades all of those to HA/Premium tiers, adds
zone redundancy, enables private endpoints and CMK on ACR.

## Security posture

- **No password auth where avoidable**: Azure AD on Postgres, RBAC on KV,
  Workload Identity on AKS pods, OIDC federation for CI runners. SAS keys
  disabled on the tfstate storage account.
- **Private endpoints**: Redis, Service Bus, ACR (prod), Key Vault. Public
  network access is the dev-only convenience that we flip off in prod.
- **Encryption at rest**: CMK on ACR (prod), Key Vault keys are HSM-backed
  (Premium SKU), Postgres uses customer-managed encryption (default).
- **Network egress controls**: NSG denies all inbound on the app subnet by
  default; AKS LoadBalancer adds specific allows.
- **Audit**: every storage account has `change_feed_enabled`; Log Analytics
  collects AKS control-plane diagnostic streams; Microsoft Defender for
  Containers is enabled on AKS in both environments.
