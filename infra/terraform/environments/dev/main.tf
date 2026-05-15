# Dev environment composition.
#
# Costs ~$140-180/month at idle; the dominant line items are the AKS app
# pool (one D4s_v5 ~ $115), the Postgres Flexible Server ($65 minimum),
# and the Service Bus Standard ($10). Everything else is below $10/each.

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
  env          = "dev"
  region_short = "eus"
  location     = "eastus"
  tags = {
    project     = "microservices-platform"
    env         = local.env
    owner       = "platform-team"
    managed-by  = "terraform"
    cost-center = "platform-${local.env}"
  }
}

module "networking" {
  source       = "../../modules/networking"
  env          = local.env
  region_short = local.region_short
  location     = local.location
  vnet_cidr    = "10.40.0.0/22"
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
  kek_id                 = ""   # CMK on dev is optional; leave default platform-managed
  kek_identity_id        = module.keyvault.kek_identity_id
  kek_identity_client_id = module.keyvault.kek_identity_client_id
  public_network_access  = true   # dev pulls images via public endpoint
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
  sku_tier                   = "Free"
  private_cluster            = false
  system_pool = {
    vm_size    = "Standard_D2s_v5"
    node_count = 2
    min_count  = 2
    max_count  = 3
  }
  app_pool = {
    vm_size    = "Standard_D2s_v5"
    node_count = 2
    min_count  = 1
    max_count  = 5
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
  sku_name            = "B_Standard_B1ms"   # burstable for dev
  storage_mb          = 32768
  high_availability   = false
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
  sku_name            = "Basic"
  family              = "C"
  capacity            = 0   # 250MB — fine for dev
  tags                = local.tags
}

module "servicebus" {
  source              = "../../modules/servicebus"
  env                 = local.env
  region_short        = local.region_short
  location            = local.location
  resource_group_name = module.networking.resource_group_name
  pe_subnet_id        = module.networking.subnet_pe_id
  sku                 = "Standard"
  capacity            = 1
  tags                = local.tags
}
