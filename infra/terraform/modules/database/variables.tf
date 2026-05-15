variable "env" { type = string }
variable "region_short" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "tenant_id" { type = string }
variable "subnet_id" { type = string }
variable "vnet_id" { type = string }
variable "keyvault_id" { type = string }

variable "sku_name" {
  type    = string
  default = "GP_Standard_D2s_v3"
}

variable "storage_mb" {
  type    = number
  default = 32768
}

variable "high_availability" {
  type    = bool
  default = false
}

variable "tags" {
  type    = map(string)
  default = {}
}
