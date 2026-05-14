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
