output "resource_group_name" { value = azurerm_resource_group.this.name }
output "resource_group_location" { value = azurerm_resource_group.this.location }
output "vnet_id" { value = azurerm_virtual_network.this.id }
output "subnet_aks_system_id" { value = azurerm_subnet.aks_system.id }
output "subnet_aks_app_id" { value = azurerm_subnet.aks_app.id }
output "subnet_postgres_id" { value = azurerm_subnet.postgres.id }
output "subnet_redis_id" { value = azurerm_subnet.redis.id }
output "subnet_pe_id" { value = azurerm_subnet.private_endpoints.id }
