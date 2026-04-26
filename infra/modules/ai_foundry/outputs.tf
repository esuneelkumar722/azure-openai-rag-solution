output "project_name" {
  value       = azurerm_ai_foundry_project.project.name
  description = "Used as AZURE_AI_PROJECT_NAME in safety evaluation scripts."
}

output "hub_name" {
  value = azurerm_ai_foundry.hub.name
}

output "hub_principal_id" {
  value       = azurerm_ai_foundry.hub.identity[0].principal_id
  description = "System-assigned managed identity of the Hub — assigned OpenAI User role."
}

output "key_vault_id" {
  value = azurerm_key_vault.ai_foundry.id
}
