output "namespace_id" { value = azurerm_servicebus_namespace.this.id }
output "namespace_name" { value = azurerm_servicebus_namespace.this.name }
output "topic_id" { value = azurerm_servicebus_topic.notifications.id }
output "subscription_id" { value = azurerm_servicebus_subscription.notification_service.id }
