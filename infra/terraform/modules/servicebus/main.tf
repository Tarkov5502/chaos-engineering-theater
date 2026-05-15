# Service Bus namespace + topic + subscription, with private endpoint.

resource "azurerm_servicebus_namespace" "this" {
  name                = "sb-platform-${var.env}-${var.region_short}"
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = var.sku
  capacity            = var.sku == "Premium" ? var.capacity : 0
  local_auth_enabled  = false   # AAD only — no SAS keys checked into Helm values

  public_network_access_enabled = var.sku == "Premium" ? false : true
  minimum_tls_version           = "1.2"
  zone_redundant                = var.sku == "Premium"

  tags = var.tags
}

resource "azurerm_servicebus_topic" "notifications" {
  name                = "platform-notifications"
  namespace_id        = azurerm_servicebus_namespace.this.id
  partitioning_enabled = false   # ordered delivery for one user
}

resource "azurerm_servicebus_subscription" "notification_service" {
  name                                 = "notification-service"
  topic_id                             = azurerm_servicebus_topic.notifications.id
  max_delivery_count                   = 5
  dead_lettering_on_message_expiration = true
  default_message_ttl                  = "P14D"
}

resource "azurerm_private_endpoint" "sb" {
  count               = var.sku == "Premium" ? 1 : 0
  name                = "pe-sb-${var.env}"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.pe_subnet_id

  private_service_connection {
    name                           = "sb-conn"
    private_connection_resource_id = azurerm_servicebus_namespace.this.id
    is_manual_connection           = false
    subresource_names              = ["namespace"]
  }
}
