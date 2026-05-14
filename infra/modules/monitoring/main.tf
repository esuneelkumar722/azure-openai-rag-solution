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

resource "azurerm_monitor_diagnostic_setting" "document_intelligence" {
  count                      = var.document_intelligence_account_id != "" ? 1 : 0
  name                       = "diag-doc-intel"
  target_resource_id         = var.document_intelligence_account_id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_log { category = "Audit" }
}

# Cosmos DB diagnostic setting — provisioned only when use_chat_history_cosmos=true.
# DataPlaneRequests logs every read/write with RU cost and status code — essential for
# diagnosing throttling (429) and unexpected latency on conversation history operations.
resource "azurerm_monitor_diagnostic_setting" "cosmos" {
  count                      = var.cosmos_account_id != "" ? 1 : 0
  name                       = "diag-cosmos"
  target_resource_id         = var.cosmos_account_id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_log { category = "DataPlaneRequests" }
  enabled_log { category = "QueryRuntimeStatistics" }
}

# Redis diagnostic setting — provisioned only when use_redis_rate_limit=true.
# Basic C0 has no log categories; only metrics are available for this tier.
# enabled_metric is the non-deprecated replacement for the metric block in azurerm 4.x.
resource "azurerm_monitor_diagnostic_setting" "redis" {
  count                      = var.redis_account_id != "" ? 1 : 0
  name                       = "diag-redis"
  target_resource_id         = var.redis_account_id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_metric { category = "AllMetrics" }
}
