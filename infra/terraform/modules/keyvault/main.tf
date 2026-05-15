# Key Vault with RBAC authorisation (not legacy access policies),
# purge protection on, soft-delete with 30-day retention.

resource "azurerm_key_vault" "this" {
  name                          = "kv-platform-${var.env}-${var.region_short}"
  location                      = var.location
  resource_group_name           = var.resource_group_name
  tenant_id                     = var.tenant_id
  sku_name                      = "premium"   # HSM-backed keys
  enable_rbac_authorization     = true
  purge_protection_enabled      = true
  soft_delete_retention_days    = 30
  public_network_access_enabled = false

  network_acls {
    bypass         = "AzureServices"
    default_action = "Deny"
    virtual_network_subnet_ids = var.allowed_subnet_ids
  }

  tags = var.tags
}

resource "azurerm_private_endpoint" "kv" {
  name                = "pe-kv-${var.env}"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.pe_subnet_id

  private_service_connection {
    name                           = "kv-conn"
    private_connection_resource_id = azurerm_key_vault.this.id
    is_manual_connection           = false
    subresource_names              = ["vault"]
  }
}

# A user-assigned identity for the CMK encryption use (handed to ACR module).
resource "azurerm_user_assigned_identity" "kek" {
  name                = "id-platform-kek-${var.env}"
  resource_group_name = var.resource_group_name
  location            = var.location

  tags = var.tags
}

# Workload identity for in-cluster services that read secrets via CSI driver.
resource "azurerm_user_assigned_identity" "workload" {
  name                = "id-platform-workload-${var.env}"
  resource_group_name = var.resource_group_name
  location            = var.location

  tags = var.tags
}

resource "azurerm_role_assignment" "workload_secret_reader" {
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.workload.principal_id
}

# Federate the workload identity to the K8s SAs of each platform service.
resource "azurerm_federated_identity_credential" "service" {
  for_each = toset(var.service_account_names)

  name                = "fc-${each.key}-${var.env}"
  resource_group_name = var.resource_group_name
  audience            = ["api://AzureADTokenExchange"]
  issuer              = var.aks_oidc_issuer_url
  parent_id           = azurerm_user_assigned_identity.workload.id
  subject             = "system:serviceaccount:${var.k8s_namespace}:${each.key}"
}
