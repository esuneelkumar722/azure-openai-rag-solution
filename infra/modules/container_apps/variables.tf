variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "environment_name" { type = string }
variable "app_name" { type = string }
variable "managed_identity_name" { type = string }
variable "log_analytics_workspace_id" { type = string }
variable "container_registry_server" { type = string }
variable "container_registry_id" { type = string }
variable "container_cpu" { type = number }
variable "container_memory" { type = string }
variable "app_env_vars" {
  type        = map(string)
  description = "Environment variables injected into the Container App."
}
variable "tags" { type = map(string) }
