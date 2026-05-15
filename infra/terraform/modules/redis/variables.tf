variable "env" { type = string }
variable "region_short" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "pe_subnet_id" { type = string }
variable "keyvault_id" { type = string }

variable "sku_name" {
  type    = string
  default = "Standard"
}
variable "family" {
  type    = string
  default = "C"
}
variable "capacity" {
  type    = number
  default = 1
}
variable "backup_storage_connection_string" {
  type      = string
  default   = ""
  sensitive = true
}

variable "tags" {
  type    = map(string)
  default = {}
}
