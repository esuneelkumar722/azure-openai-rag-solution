variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "project_name" { type = string }
variable "environment" { type = string }
variable "resource_token" { type = string }
variable "storage_account_id" { type = string }
variable "app_insights_id" { type = string }
variable "openai_endpoint" { type = string }
variable "openai_account_id" { type = string }
variable "managed_identity_principal_id" { type = string }
variable "user_object_id" { type = string }
variable "tags" { type = map(string) }

variable "deployer_ip_rules" {
  type        = list(string)
  default     = []
  description = "Optional list of IPv4 addresses or CIDR ranges allowed through the Key Vault firewall. Use when developing without private endpoints; leave empty in production with private endpoints enabled."
}
