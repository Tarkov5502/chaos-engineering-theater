output "resource_group_name" { value = module.networking.resource_group_name }
output "aks_cluster_name" { value = module.aks.cluster_name }
output "acr_login_server" { value = module.acr.login_server }
output "keyvault_uri" { value = module.keyvault.uri }
output "workload_identity_client_id" {
  value       = module.keyvault.workload_identity_client_id
  description = "Use this as PLATFORM_WORKLOAD_IDENTITY_CLIENT_ID in the SecretProviderClass templates."
}
output "postgres_fqdn" { value = module.database.fqdn }
output "redis_hostname" { value = module.redis.hostname }
output "servicebus_namespace" { value = module.servicebus.namespace_name }
