variable "location" {
  type        = string
  default     = "eastus2"
  description = "Azure region for all resources."
}

variable "search_location" {
  type        = string
  default     = "eastus"
  description = "Azure region for AI Search. Can differ from location when the primary region has no Standard tier capacity."
}

variable "environment" {
  type        = string
  default     = "dev"
  description = "Deployment environment. Affects resource naming."
  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "Must be 'dev' or 'prod'."
  }
}

variable "project_name" {
  type        = string
  default     = "aoairag"
  description = "Short project name used in resource naming. Lowercase, no dashes (Storage/ACR naming rules)."
}

variable "user_object_id" {
  type        = string
  default     = ""
  description = <<-EOT
    Azure AD object ID of your personal user account.
    When set, assigns the same RBAC roles as the Container App so you can
    run prepdocs.py locally using 'az login' without additional manual setup.
    Find yours with: az ad signed-in-user show --query id -o tsv
  EOT
}

# --- Azure OpenAI ---
# GPT-4o (2024-11-20) retired March 31 2026.
# Current recommended model: gpt-5.1 (2025-11-13) — GA in all Azure regions.
# To keep an existing gpt-4o deployment, override in terraform.tfvars:
#   openai_chat_model         = "gpt-4o"
#   openai_chat_model_version = "2024-11-20"
variable "openai_chat_model" {
  type        = string
  default     = "gpt-5.1"
  description = "Chat model. Default is gpt-5.1 (current recommended). Override to gpt-4o if still on an existing deployment."
}

variable "openai_chat_model_version" {
  type    = string
  default = "2025-11-13"
}

variable "openai_chat_capacity" {
  type        = number
  default     = 10
  description = "Chat model capacity in thousands of TPM. 10 = 10,000 TPM."
}

variable "openai_api_version" {
  type        = string
  default     = "2024-10-21"
  description = "Azure OpenAI REST API version used by the application. Update here to roll across all environments without a code change."
}

# --- Monitoring alerts ---
variable "alert_email_addresses" {
  type        = list(string)
  default     = []
  description = "Email addresses notified when an Azure Monitor alert fires. Empty disables email notifications (use webhook only)."
}

variable "alert_webhook_url" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Optional webhook URL for Slack, Teams, PagerDuty, or any custom HTTPS endpoint. Empty disables webhook notifications."
}

variable "openai_embedding_model" {
  type    = string
  default = "text-embedding-3-large"
}

variable "openai_embedding_model_version" {
  type    = string
  default = "1"
}

variable "openai_embedding_capacity" {
  type        = number
  default     = 30
  description = "Embedding model capacity in thousands of TPM. 30 = 30,000 TPM."
}

# --- Azure AI Search ---
variable "search_sku" {
  type        = string
  default     = "standard"
  description = "AI Search SKU. Must be 'standard' or higher — semantic ranker requires Standard+."
}

# --- Container App resource allocation ---
variable "container_cpu" {
  type    = number
  default = 0.5
}

variable "container_memory" {
  type    = string
  default = "1Gi"
}

variable "container_min_replicas" {
  type        = number
  default     = 1
  description = "Minimum Container App replicas. 1 keeps a warm instance to avoid cold start latency."
}

variable "container_max_replicas" {
  type        = number
  default     = 5
  description = "Maximum Container App replicas. Caps horizontal scale-out spend. Raise for high-traffic prod."
}

variable "scale_concurrent_requests" {
  type        = number
  default     = 10
  description = "Concurrent HTTP requests per replica before a new replica is added. Tune based on average request latency."
}
