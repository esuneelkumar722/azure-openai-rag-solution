output "resource_group_name" {
  value = azurerm_resource_group.main.name
}

output "app_url" {
  value       = module.container_apps.app_url
  description = "Public URL of the deployed application."
}

output "openai_endpoint" {
  value = module.openai.endpoint
}

output "search_endpoint" {
  value = module.search.endpoint
}

output "storage_account_name" {
  value = module.storage.storage_account_name
}

output "document_intelligence_endpoint" {
  value = module.document_intelligence.endpoint
}

output "speech_region" {
  value       = try(module.speech[0].region, "")
  description = "Region of the Azure Speech resource (empty when speech features are disabled)."
}

output "speech_resource_id" {
  value       = try(module.speech[0].account_id, "")
  description = "Resource ID of the Azure Speech account (empty when speech features are disabled)."
}

output "container_registry_server" {
  value = module.container_registry.login_server
}

output "managed_identity_client_id" {
  value       = module.container_apps.managed_identity_client_id
  description = "Set as AZURE_CLIENT_ID in your local .env to use managed identity via DefaultAzureCredential."
}

output "app_insights_connection_string" {
  value     = module.monitoring.app_insights_connection_string
  sensitive = true
}

output "content_safety_endpoint" {
  value       = try(module.content_safety[0].endpoint, "")
  description = "Azure AI Content Safety endpoint (empty when use_content_safety = false)."
}

output "container_app_name" {
  value       = module.container_apps.app_name
  description = "Name of the backend Container App."
}

output "ingestion_job_name" {
  value       = module.ingestion_job.job_name
  description = "Name of the ingestion Container App Job."
}

output "openai_chat_deployment" {
  value       = var.openai_chat_model
  description = "Azure OpenAI chat deployment name (matches the model name used at deploy time)."
}

output "ai_project_name" {
  value       = var.use_ai_project ? module.ai_foundry[0].project_name : ""
  description = "Azure AI Foundry project name for safety evaluation. Empty when use_ai_project=false."
}
