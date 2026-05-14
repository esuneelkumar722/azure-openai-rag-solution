variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "cosmos_account_name" { type = string }
variable "database_name" { type = string }
variable "container_name" { type = string }
variable "tags" { type = map(string) }

variable "conversation_ttl_seconds" {
  type        = number
  default     = -1
  description = "TTL in seconds for conversation items. -1 disables TTL (items live forever). 7776000 = 90 days."
}
