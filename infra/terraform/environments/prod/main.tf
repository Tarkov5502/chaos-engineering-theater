# Production composition. Differs from dev in:
#   - SKU tier "Standard" on AKS (uptime SLA), private cluster
#   - Postgres SKU upgraded, HA enabled, GRS backup
#   - Redis Premium with backup + zone redundancy
#   - Service Bus Premium with private endpoint
#   - ACR with CMK and locked-down network ACL

terraform {
  required_version = ">= 1.7"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.0" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

provider "azurerm" {
  features {
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
    key_vault {
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = true
    }
  }
}

data "azurerm_client_config" "current" {}

locals {
  env          = "prod"
  region_short = "eus"
  location     = "eastus"
  tags = {
    project     = "microservices-platform"
    env         = local.env
    owner       = "platform-team"
    managed-by  = "terraform"
    cost-center = "platform-${local.env}"
    compliance  = "production-pii"
  }
}

module "networking" {
  source       = "../../modules/networking"
  env          = local.env
  region_short = local.region_short
  location     = local.location
  vnet_cidr    = "10.50.0.0/22"
  tags         = local.tags
}

module "monitoring" {
  source              = "../../modules/monitoring"
  env                 = local.env
  region_short        = local.region_short
  location            = local.location
  resource_group_name = module.networking.resource_group_name
  tags                = local.tags
}

module "keyvault" {
  source              = "../../modules/keyvault"
  env                 = local.env
  region_short        = local.region_short
  location            = local.location
  resource_group_name = module.networking.resource_group_name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  pe_subnet_id        = module.networking.subnet_pe_id
  allowed_subnet_ids  = [module.networking.subnet_aks_app_id, module.networking.subnet_aks_system_id]
  aks_oidc_issuer_url = module.aks.oidc_issuer_url
  tags                = local.tags
}

module "acr" {
  source                 = "../../modules/acr"
  env                    = local.env
  region_short           = local.region_short
  location               = local.location
  resource_group_name    = module.networking.resource_group_name
  kek_id                 = ""   # populate after creating the CMK; chicken/egg first apply
  kek_identity_id        = module.keyvault.kek_identity_id
  kek_identity_client_id = module.keyvault.kek_identity_client_id
  public_network_access  = false
  tags                   = local.tags
}

module "aks" {
  source                     = "../../modules/aks"
  env                        = local.env
  location                   = local.location
  resource_group_name        = module.networking.resource_group_name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  subnet_system_id           = module.networking.subnet_aks_system_id
  subnet_app_id              = module.networking.subnet_aks_app_id
  log_analytics_workspace_id = module.monitoring.workspace_id
  acr_id                     = module.acr.id
  kubernetes_version         = "1.30"
  sku_tier                   = "Standard"
  private_cluster            = true
  system_pool = {
    vm_size    = "Standard_D4s_v5"
    node_count = 3
    min_count  = 3
    max_count  = 5
  }
  app_pool = {
    vm_size    = "Standard_D8s_v5"
    node_count = 3
    min_count  = 3
    max_count  = 20
  }
  tags = local.tags
}

module "database" {
  source              = "../../modules/database"
  env                 = local.env
  region_short        = local.region_short
  location            = local.location
  resource_group_name = module.networking.resource_group_name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  subnet_id           = module.networking.subnet_postgres_id
  vnet_id             = module.networking.vnet_id
  keyvault_id         = module.keyvault.id
  sku_name            = "GP_Standard_D4s_v3"
  storage_mb          = 131072
  high_availability   = true
  tags                = local.tags
}

module "redis" {
  source              = "../../modules/redis"
  env                 = local.env
  region_short        = local.region_short
  location            = local.location
  resource_group_name = module.networking.resource_group_name
  pe_subnet_id        = module.networking.subnet_pe_id
  keyvault_id         = module.keyvault.id
  sku_name            = "Premium"
  family              = "P"
  capacity            = 1   # 6 GB
  tags                = local.tags
}

module "servicebus" {
  source              = "../../modules/servicebus"
  env                 = local.env
  region_short        = local.region_short
  location            = local.location
  resource_group_name = module.networking.resource_group_name
  pe_subnet_id        = module.networking.subnet_pe_id
  sku                 = "Premium"
  capacity            = 1
  tags                = local.tags
}
