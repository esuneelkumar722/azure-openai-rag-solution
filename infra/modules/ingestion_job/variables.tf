variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "container_app_environment_id" {
  type        = string
  description = "Shared Container Apps environment ID (same as the web app)."
}
variable "job_name" { type = string }
variable "registry_server" { type = string }
variable "managed_identity_id" { type = string }
variable "managed_identity_client_id" { type = string }
variable "storage_account_id" { type = string }
variable "storage_account_name" { type = string }
variable "storage_connection_string" {
  type      = string
  sensitive = true
  description = "Primary connection string — used by KEDA to monitor queue length."
}
variable "documents_container_name" { type = string }
variable "app_env_vars" {
  type        = map(string)
  description = "App environment variables (same set as the web app)."
}
variable "tags" { type = map(string) }

variable "ingestion_max_retries" {
  type        = number
  default     = 3
  description = "Maximum number of times a queue message is attempted before being moved to the dead-letter queue."
}
