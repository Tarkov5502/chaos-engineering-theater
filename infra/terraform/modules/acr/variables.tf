variable "env" { type = string }
variable "region_short" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "kek_id" {
  type        = string
  description = "Key Vault key for ACR encryption-at-rest."
}
variable "kek_identity_id" { type = string }
variable "kek_identity_client_id" { type = string }
variable "public_network_access" {
  type    = bool
  default = true   # private endpoints planned; flip false when we cut over
}
variable "tags" {
  type    = map(string)
  default = {}
}
