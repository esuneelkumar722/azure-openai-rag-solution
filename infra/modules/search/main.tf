resource "azurerm_search_service" "main" {
  name                = var.search_service_name
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = var.sku
  # Disable API key authentication — access via managed identity only
  local_authentication_enabled = false
  # Enable semantic ranking. "free" = 1,000 queries/month included with Standard tier.
  semantic_search_sku = "free"
  tags                = var.tags
}
