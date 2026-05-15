variable "env" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "tenant_id" { type = string }
variable "subnet_system_id" { type = string }
variable "subnet_app_id" { type = string }
variable "log_analytics_workspace_id" { type = string }
variable "acr_id" {
  type    = string
  default = ""
}

variable "kubernetes_version" {
  type    = string
  default = "1.30"
}

variable "sku_tier" {
  type    = string
  default = "Standard"
}

variable "private_cluster" {
  type    = bool
  default = false
}

variable "admin_aad_group_ids" {
  type    = list(string)
  default = []
}

variable "system_pool" {
  type = object({
    vm_size    = string
    node_count = number
    min_count  = number
    max_count  = number
  })
  default = {
    vm_size    = "Standard_D2s_v5"
    node_count = 2
    min_count  = 2
    max_count  = 3
  }
}

variable "app_pool" {
  type = object({
    vm_size    = string
    node_count = number
    min_count  = number
    max_count  = number
  })
  default = {
    vm_size    = "Standard_D4s_v5"
    node_count = 2
    min_count  = 2
    max_count  = 10
  }
}

variable "tags" {
  type    = map(string)
  default = {}
}
