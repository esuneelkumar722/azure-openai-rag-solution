variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "registry_name" { type = string }
variable "tags" { type = map(string) }

variable "sku" {
  type        = string
  default     = "Basic"
  description = "ACR SKU. Basic for dev, Standard for production (webhooks, higher throughput)."
}
