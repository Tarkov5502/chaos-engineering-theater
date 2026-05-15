variable "env" { type = string }
variable "region_short" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "tenant_id" { type = string }
variable "pe_subnet_id" { type = string }
variable "allowed_subnet_ids" { type = list(string) }
variable "aks_oidc_issuer_url" { type = string }
variable "k8s_namespace" {
  type    = string
  default = "platform"
}
variable "service_account_names" {
  type        = list(string)
  description = "K8s SA names that should be allowed to read secrets via workload identity."
  default     = [
    "api-gateway",
    "user-service",
    "task-service",
    "notification-service",
    "chaos-controller",
  ]
}
variable "tags" {
  type    = map(string)
  default = {}
}
