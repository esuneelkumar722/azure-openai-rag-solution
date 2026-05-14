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

variable "github_repo" {
  type        = string
  default     = "esuneelkumar722/azure-openai-rag-solution"
  description = "GitHub repo (owner/name) allowed to use OIDC to authenticate as the managed identity."
}

variable "resource_group_id" {
  type        = string
  description = "Resource group resource ID — needed to grant Contributor role for Terraform CI/CD."
}

variable "redis_url" {
  type        = string
  default     = ""
  sensitive   = true
  description = <<-EOT
    TLS Redis connection URL (rediss://...) for distributed rate-limit counters.
    When set, the URL is stored as a Container App secret and injected as REDIS_URL.
    When empty (default), the app falls back to per-process MemoryStorage.
  EOT
}

variable "infrastructure_subnet_id" {
  type        = string
  default     = null
  description = "Subnet ID for the Container Apps Environment. null = Azure-managed networking."
}

variable "container_min_replicas" {
  type        = number
  default     = 1
  description = "Minimum number of Container App replicas. 1 ensures no cold starts."
}

variable "container_max_replicas" {
  type        = number
  default     = 5
  description = "Maximum number of Container App replicas. Caps horizontal scale-out under load."
}

variable "scale_concurrent_requests" {
  type        = number
  default     = 10
  description = "Concurrent HTTP requests per replica before scaling out. Tune based on average request latency."
}
