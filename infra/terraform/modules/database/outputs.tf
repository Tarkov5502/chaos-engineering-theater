output "server_id" { value = azurerm_postgresql_flexible_server.this.id }
output "fqdn" { value = azurerm_postgresql_flexible_server.this.fqdn }
output "users_db" { value = azurerm_postgresql_flexible_server_database.users.name }
output "tasks_db" { value = azurerm_postgresql_flexible_server_database.tasks.name }
