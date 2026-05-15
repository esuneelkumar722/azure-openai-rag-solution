resource "azurerm_storage_account" "main" {
  name                     = var.storage_account_name
  resource_group_name      = var.resource_group_name
  location                 = var.location
  account_tier             = "Standard"
  # ZRS replicates data across three availability zones in the region,
  # protecting against single-zone failures without cross-region latency.
  account_replication_type = var.replication_type
  # Disable public blob access — the app uses managed identity, not SAS URLs
  allow_nested_items_to_be_public = false
  # Hard-disable plaintext HTTP and pin the floor at TLS 1.2. Both are azurerm
  # 4.x defaults today, but pinning explicitly protects against future provider
  # default changes and provides auditable evidence of TLS enforcement.
  https_traffic_only_enabled = true
  min_tls_version            = "TLS1_2"
  tags                       = var.tags
}

resource "azurerm_storage_container" "documents" {
  name                  = var.documents_container_name
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"
}

# Separate container for extracted images (used when use_multimodal = true)
resource "azurerm_storage_container" "images" {
  name                  = var.images_container_name
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"
}
