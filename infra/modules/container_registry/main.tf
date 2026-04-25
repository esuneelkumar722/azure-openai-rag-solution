resource "azurerm_container_registry" "main" {
  name                = var.registry_name
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = "Basic"
  # Admin credentials disabled — Container Apps pulls images via managed identity
  admin_enabled = false
  tags          = var.tags
}
