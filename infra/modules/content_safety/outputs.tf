output "endpoint" {
  value       = azurerm_cognitive_account.main.endpoint
  description = "Content Safety REST endpoint — set as AZURE_CONTENT_SAFETY_ENDPOINT."
}

output "account_id" {
  value       = azurerm_cognitive_account.main.id
  description = "Resource ID used for RBAC role assignments."
}
