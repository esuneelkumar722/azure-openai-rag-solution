output "app_url" {
  value = "https://${azurerm_container_app.backend.ingress[0].fqdn}"
}

output "managed_identity_principal_id" {
  value       = azurerm_user_assigned_identity.main.principal_id
  description = "Used in root module to assign RBAC roles to all Azure services."
}

output "managed_identity_client_id" {
  value = azurerm_user_assigned_identity.main.client_id
}
