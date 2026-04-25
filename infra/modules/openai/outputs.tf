output "endpoint" {
  # The custom subdomain endpoint is required for token-based auth.
  # Constructed from the account name since Terraform caches the regional
  # endpoint in state until the next full refresh.
  value = "https://${azurerm_cognitive_account.main.name}.openai.azure.com/"
}

output "account_id" {
  value = azurerm_cognitive_account.main.id
}
