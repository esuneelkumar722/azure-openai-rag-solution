output "endpoint" {
  value = "https://${azurerm_search_service.main.name}.search.windows.net"
}

output "search_service_id" {
  value = azurerm_search_service.main.id
}
