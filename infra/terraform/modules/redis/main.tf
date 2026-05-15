# Azure Cache for Redis with private endpoint.

resource "azurerm_redis_cache" "this" {
  name                          = "redis-platform-${var.env}-${var.region_short}"
  location                      = var.location
  resource_group_name           = var.resource_group_name
  capacity                      = var.capacity
  family                        = var.family
  sku_name                      = var.sku_name
  minimum_tls_version           = "1.2"
  non_ssl_port_enabled          = false
  public_network_access_enabled = false
  redis_version                 = "6"

  redis_configuration {
    maxmemory_policy           = "allkeys-lru"
    rdb_backup_enabled         = var.sku_name == "Premium"
    rdb_backup_frequency       = var.sku_name == "Premium" ? 60 : null
    rdb_backup_max_snapshot_count = var.sku_name == "Premium" ? 1 : null
    rdb_storage_connection_string = var.sku_name == "Premium" ? var.backup_storage_connection_string : null
  }

  tags = var.tags
}

resource "azurerm_private_endpoint" "redis" {
  name                = "pe-redis-${var.env}"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.pe_subnet_id

  private_service_connection {
    name                           = "redis-conn"
    private_connection_resource_id = azurerm_redis_cache.this.id
    is_manual_connection           = false
    subresource_names              = ["redisCache"]
  }

  tags = var.tags
}

resource "azurerm_key_vault_secret" "redis_url" {
  name         = "redis-url"
  key_vault_id = var.keyvault_id
  value        = "rediss://:${azurerm_redis_cache.this.primary_access_key}@${azurerm_redis_cache.this.hostname}:${azurerm_redis_cache.this.ssl_port}/0"
  content_type = "text/plain"
}
