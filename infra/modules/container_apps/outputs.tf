output "app_url" {
  value = "https://${azurerm_container_app.backend.ingress[0].fqdn}"
}

output "app_name" {
  value       = azurerm_container_app.backend.name
  description = "Name of the backend Container App."
}

output "app_id" {
  value       = azurerm_container_app.backend.id
  description = "Resource ID of the backend Container App — used to scope Azure Monitor alerts."
}

output "environment_id" {
  value       = azurerm_container_app_environment.main.id
  description = "Shared by the web app and ingestion job — both run in the same environment."
}

output "managed_identity_id" {
  value = azurerm_user_assigned_identity.main.id
}

output "managed_identity_principal_id" {
  value       = azurerm_user_assigned_identity.main.principal_id
  description = "Used in root module to assign RBAC roles to all Azure services."
}

output "managed_identity_client_id" {
  value = azurerm_user_assigned_identity.main.client_id
}
