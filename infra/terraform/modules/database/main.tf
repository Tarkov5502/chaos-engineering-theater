# Postgres Flexible Server with private VNet integration.
#
# Why Flexible (not Single): supports VNet integration, zone-redundant HA,
# and per-DB scaling that Single Server can't do.

resource "random_password" "admin" {
  length      = 32
  special     = true
  min_special = 4
  override_special = "!@#$%^&*()-_+="
}

resource "azurerm_private_dns_zone" "postgres" {
  name                = "${var.env}.postgres.database.azure.com"
  resource_group_name = var.resource_group_name
}

resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  name                  = "pgsql-${var.env}-vnet-link"
  resource_group_name   = var.resource_group_name
  private_dns_zone_name = azurerm_private_dns_zone.postgres.name
  virtual_network_id    = var.vnet_id
  registration_enabled  = false
}

resource "azurerm_postgresql_flexible_server" "this" {
  name                          = "pg-platform-${var.env}-${var.region_short}"
  resource_group_name           = var.resource_group_name
  location                      = var.location
  version                       = "16"
  delegated_subnet_id           = var.subnet_id
  private_dns_zone_id           = azurerm_private_dns_zone.postgres.id
  administrator_login           = "platformadmin"
  administrator_password        = random_password.admin.result
  zone                          = "1"
  storage_mb                    = var.storage_mb
  storage_tier                  = "P10"
  sku_name                      = var.sku_name
  backup_retention_days         = 14
  geo_redundant_backup_enabled  = var.env == "prod"
  public_network_access_enabled = false
  auto_grow_enabled             = true

  dynamic "high_availability" {
    for_each = var.high_availability ? [1] : []
    content {
      mode                      = "ZoneRedundant"
      standby_availability_zone = "2"
    }
  }

  authentication {
    password_auth_enabled         = true
    active_directory_auth_enabled = true
    tenant_id                     = var.tenant_id
  }

  maintenance_window {
    day_of_week  = 0   # Sunday
    start_hour   = 4
    start_minute = 0
  }

  tags = var.tags

  depends_on = [azurerm_private_dns_zone_virtual_network_link.postgres]
}

resource "azurerm_postgresql_flexible_server_database" "users" {
  name      = "users"
  server_id = azurerm_postgresql_flexible_server.this.id
  charset   = "UTF8"
  collation = "en_US.utf8"

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_postgresql_flexible_server_database" "tasks" {
  name      = "tasks"
  server_id = azurerm_postgresql_flexible_server.this.id
  charset   = "UTF8"
  collation = "en_US.utf8"

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_postgresql_flexible_server_configuration" "log_statements" {
  name      = "log_statement"
  server_id = azurerm_postgresql_flexible_server.this.id
  value     = "ddl"
}

resource "azurerm_postgresql_flexible_server_configuration" "ssl_required" {
  name      = "require_secure_transport"
  server_id = azurerm_postgresql_flexible_server.this.id
  value     = "ON"
}

# Stash the connection string in Key Vault for the service to consume.
resource "azurerm_key_vault_secret" "user_service_dsn" {
  name         = "user-service-pg-dsn"
  key_vault_id = var.keyvault_id
  value        = "postgresql://platformadmin:${random_password.admin.result}@${azurerm_postgresql_flexible_server.this.fqdn}:5432/users?sslmode=require"
  content_type = "text/plain"
}

resource "azurerm_key_vault_secret" "task_service_dsn" {
  name         = "task-service-pg-dsn"
  key_vault_id = var.keyvault_id
  value        = "postgresql://platformadmin:${random_password.admin.result}@${azurerm_postgresql_flexible_server.this.fqdn}:5432/tasks?sslmode=require"
  content_type = "text/plain"
}
