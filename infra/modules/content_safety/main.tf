resource "azurerm_cognitive_account" "main" {
  name                = var.account_name
  location            = var.location
  resource_group_name = var.resource_group_name
  kind                = "ContentSafety"
  sku_name            = "S0"

  # Custom subdomain is required for Entra ID (AAD) token authentication so
  # the managed identity can call the service without API keys.
  custom_subdomain_name = var.account_name

  tags = var.tags
}
