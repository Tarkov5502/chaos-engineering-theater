variable "env" {
  type        = string
  description = "Environment short name (dev/prod)."
}

variable "location" {
  type    = string
  default = "eastus"
}

variable "region_short" {
  type = string
}

variable "vnet_cidr" {
  type    = string
  default = "10.40.0.0/22"
}

variable "tags" {
  type    = map(string)
  default = {}
}
