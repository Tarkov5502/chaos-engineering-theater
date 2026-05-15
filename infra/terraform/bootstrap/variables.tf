variable "location" {
  description = "Azure region (long form, e.g. eastus)."
  type        = string
  default     = "eastus"
}

variable "region_short" {
  description = "Short region name used in resource names (e.g. eus)."
  type        = string
  default     = "eus"
}
