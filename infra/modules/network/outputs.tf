output "container_apps_subnet_id" {
  value       = azurerm_subnet.container_apps.id
  description = "Subnet ID for the Container Apps Environment infrastructure."
}

output "vnet_id" {
  value = azurerm_virtual_network.main.id
}
