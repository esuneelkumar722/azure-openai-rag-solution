variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "vnet_name" { type = string }
variable "tags" { type = map(string) }

# Resource IDs for private endpoint targets
variable "openai_account_id" { type = string }
variable "search_service_id" { type = string }
variable "storage_account_id" { type = string }
