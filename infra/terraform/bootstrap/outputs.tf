output "resource_group_name" {
  value       = azurerm_resource_group.tfstate.name
  description = "Drop this into each environment's backend.tf."
}

output "storage_account_name" {
  value       = azurerm_storage_account.tfstate.name
  description = "Drop this into each environment's backend.tf."
}

output "container_name" {
  value = azurerm_storage_container.tfstate.name
}

output "ci_identity_client_id" {
  value       = azurerm_user_assigned_identity.ci.client_id
  description = "Federate the GitHub Actions OIDC token to this client_id."
}

output "ci_identity_principal_id" {
  value = azurerm_user_assigned_identity.ci.principal_id
}
