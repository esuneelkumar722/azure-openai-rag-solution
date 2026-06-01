variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "log_analytics_name" { type = string }
variable "app_insights_name" { type = string }
variable "use_application_insights" { type = bool }
variable "tags" { type = map(string) }

# Diagnostic settings — resource IDs to attach platform logs to Log Analytics.
# Empty string = skip that diagnostic setting (resource not provisioned).
variable "openai_account_id" {
  type    = string
  default = ""
}
variable "search_service_id" {
  type    = string
  default = ""
}
variable "storage_account_blob_id" {
  type        = string
  default     = ""
  description = "The blob services sub-resource ID (storage_account_id + '/blobServices/default')."
}

variable "document_intelligence_account_id" {
  type        = string
  default     = ""
  description = "Resource ID of the Document Intelligence account. Empty = skip diagnostic setting."
}

variable "cosmos_account_id" {
  type        = string
  default     = ""
  description = "Resource ID of the Cosmos DB account. Empty = skip (use_chat_history_cosmos=false)."
}

variable "redis_account_id" {
  type        = string
  default     = ""
  description = "Resource ID of the Redis Cache account."
}

variable "use_cosmos" {
  type    = bool
  default = false
}

variable "use_redis" {
  type    = bool
  default = false
}
