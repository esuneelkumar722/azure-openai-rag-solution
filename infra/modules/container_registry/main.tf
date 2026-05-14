resource "azurerm_container_registry" "main" {
  name                = var.registry_name
  resource_group_name = var.resource_group_name
  location            = var.location
  # Standard enables webhooks, content trust, and higher throughput.
  # Basic lacks these production features and has lower storage/throughput limits.
  sku                 = var.sku
  # Admin credentials disabled — Container Apps pulls images via managed identity
  admin_enabled = false
  tags          = var.tags
}
