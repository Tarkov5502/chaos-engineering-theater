# Azure Container Registry.
#
# Premium SKU only — needed for: private endpoints, content trust, zone
# redundancy, vulnerability scanning (Defender for Containers).

resource "azurerm_container_registry" "this" {
  name                          = "acrplatform${var.env}${var.region_short}"
  resource_group_name           = var.resource_group_name
  location                      = var.location
  sku                           = "Premium"
  admin_enabled                 = false
  public_network_access_enabled = var.public_network_access
  zone_redundancy_enabled       = true
  data_endpoint_enabled         = true

  retention_policy_in_days = 30

  trust_policy_enabled = true   # Notary v1 (content trust)

  encryption {
    key_vault_key_id   = var.kek_id
    identity_client_id = var.kek_identity_client_id
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [var.kek_identity_id]
  }

  network_rule_set {
    default_action = var.public_network_access ? "Allow" : "Deny"
    ip_rule        = []
  }

  tags = var.tags
}
