variable "resource_group_name" { type = string }
variable "resource_group_id"   { type = string }
variable "location"            { type = string }
variable "tags"                { type = map(string) }

variable "action_group_name" {
  type        = string
  description = "Short name for the Azure Monitor action group (max 12 chars used as short_name)."
}

variable "alert_email_addresses" {
  type        = list(string)
  default     = []
  description = "Email addresses notified when any alert fires. Empty list = no email recipients (use webhook only)."
}

variable "alert_webhook_url" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Optional incoming webhook URL (Slack, Teams, PagerDuty) for alert notifications. Empty = disabled."
}

# Resource IDs of the services to monitor. Each is optional — alerts on a
# resource are only created when its ID is non-empty, so conditional services
# (Cosmos, Redis) do not require additional flag plumbing.

variable "openai_account_id" {
  type        = string
  default     = ""
  description = "Azure OpenAI account resource ID. Empty = skip OpenAI alerts."
}

variable "search_service_id" {
  type        = string
  default     = ""
  description = "Azure AI Search resource ID. Empty = skip Search alerts."
}

variable "container_app_id" {
  type        = string
  default     = ""
  description = "Backend Container App resource ID. Empty = skip Container App alerts."
}

variable "cosmos_account_id" {
  type        = string
  default     = ""
  description = "Cosmos DB account resource ID."
}

variable "use_cosmos" {
  type        = bool
  default     = false
  description = "Set to true when Cosmos DB is provisioned so the throttling alert is created."
}

variable "storage_account_id" {
  type        = string
  default     = ""
  description = "Storage account resource ID (used for ingestion queue depth alert). Empty = skip."
}
