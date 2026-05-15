# Bootstrap: provisions the remote-state backend itself.
#
# Chicken-and-egg: we can't manage the state backend with Terraform unless
# Terraform's state already lives somewhere. This module is run exactly
# once per region using a local state file, after which environments use
# the storage account it created as their backend.
#
# After `terraform apply` here, copy the outputs into each environment's
# `backend.tf` and run `terraform init -migrate-state` once.

resource "azurerm_resource_group" "tfstate" {
  name     = "rg-platform-tfstate-${var.region_short}"
  location = var.location

  tags = local.tags
}

resource "azurerm_storage_account" "tfstate" {
  name                            = "stplatform${var.region_short}${random_string.suffix.result}"
  resource_group_name             = azurerm_resource_group.tfstate.name
  location                        = azurerm_resource_group.tfstate.location
  account_tier                    = "Standard"
  account_replication_type        = "ZRS"
  account_kind                    = "StorageV2"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  public_network_access_enabled   = true       # state operations come from CI runners
  shared_access_key_enabled       = false      # CI authenticates with OIDC + AAD; no SAS keys

  blob_properties {
    versioning_enabled       = true
    change_feed_enabled      = true
    last_access_time_enabled = true

    delete_retention_policy {
      days = 30
    }
    container_delete_retention_policy {
      days = 30
    }
  }

  tags = local.tags
}

resource "azurerm_storage_container" "tfstate" {
  name                  = "tfstate"
  storage_account_id    = azurerm_storage_account.tfstate.id
  container_access_type = "private"
}

# Workload identity for CI runners. The GitHub Actions OIDC token federates
# to this identity; it has the minimum permissions to read/write state.
resource "azurerm_user_assigned_identity" "ci" {
  name                = "id-platform-ci-${var.region_short}"
  resource_group_name = azurerm_resource_group.tfstate.name
  location            = azurerm_resource_group.tfstate.location

  tags = local.tags
}

resource "azurerm_role_assignment" "ci_state_rw" {
  scope                = azurerm_storage_account.tfstate.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.ci.principal_id
}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

locals {
  tags = {
    project     = "microservices-platform"
    owner       = "platform-team"
    managed-by  = "terraform"
    cost-center = "platform-shared"
    component   = "tfstate"
  }
}
