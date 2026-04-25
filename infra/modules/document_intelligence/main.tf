resource "azurerm_cognitive_account" "main" {
  name                = var.account_name
  location            = var.location
  resource_group_name = var.resource_group_name
  # "FormRecognizer" is the Terraform kind for Azure Document Intelligence v4
  kind     = "FormRecognizer"
  sku_name = "S0"
  tags     = var.tags
}
