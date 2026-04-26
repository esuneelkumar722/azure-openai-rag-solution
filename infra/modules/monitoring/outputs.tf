output "log_analytics_workspace_id" {
  value = azurerm_log_analytics_workspace.main.id
}

output "app_insights_connection_string" {
  value     = var.use_application_insights ? azurerm_application_insights.main[0].connection_string : ""
  sensitive = true
}

output "app_insights_id" {
  value       = var.use_application_insights ? azurerm_application_insights.main[0].id : ""
  description = "Resource ID — required by AI Foundry Hub."
}
