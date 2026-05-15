output "id" { value = azurerm_key_vault.this.id }
output "name" { value = azurerm_key_vault.this.name }
output "uri" { value = azurerm_key_vault.this.vault_uri }
output "kek_identity_id" { value = azurerm_user_assigned_identity.kek.id }
output "kek_identity_client_id" { value = azurerm_user_assigned_identity.kek.client_id }
output "workload_identity_id" { value = azurerm_user_assigned_identity.workload.id }
output "workload_identity_client_id" { value = azurerm_user_assigned_identity.workload.client_id }
