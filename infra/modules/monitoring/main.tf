resource "azurerm_log_analytics_workspace" "main" {
  name                = var.log_analytics_name
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = var.tags
}

resource "azurerm_application_insights" "main" {
  count = var.use_application_insights ? 1 : 0

  name                = var.app_insights_name
  location            = var.location
  resource_group_name = var.resource_group_name
  workspace_id        = azurerm_log_analytics_workspace.main.id
  application_type    = "web"
  tags                = var.tags
}

# ─────────────────────────────────────────────────────────────────────────────
# Diagnostic settings — ship platform logs and metrics from Azure services
# to Log Analytics for centralized monitoring, alerting, and troubleshooting.
# Without these, Azure service-level issues (throttling, auth failures, etc.)
# are invisible in the monitoring stack.
# ─────────────────────────────────────────────────────────────────────────────

resource "azurerm_monitor_diagnostic_setting" "openai" {
  count                      = var.openai_account_id != "" ? 1 : 0
  name                       = "diag-openai"
  target_resource_id         = var.openai_account_id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_log { category = "Audit" }
  enabled_log { category = "RequestResponse" }
  metric { category = "AllMetrics" }
}

resource "azurerm_monitor_diagnostic_setting" "search" {
  count                      = var.search_service_id != "" ? 1 : 0
  name                       = "diag-search"
  target_resource_id         = var.search_service_id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_log { category = "OperationLogs" }
  metric { category = "AllMetrics" }
}

resource "azurerm_monitor_diagnostic_setting" "storage_blob" {
  count                      = var.storage_account_blob_id != "" ? 1 : 0
  name                       = "diag-storage-blob"
  target_resource_id         = var.storage_account_blob_id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_log { category = "StorageRead" }
  enabled_log { category = "StorageWrite" }
  enabled_log { category = "StorageDelete" }
  metric { category = "Transaction" }
}
