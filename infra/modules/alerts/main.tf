locals {
  webhook_url_list = var.alert_webhook_url != "" ? [var.alert_webhook_url] : []
}

resource "azurerm_monitor_action_group" "main" {
  name                = var.action_group_name
  resource_group_name = var.resource_group_name
  short_name          = substr(var.action_group_name, 0, 12)
  tags                = var.tags

  # Each email_receiver gets every alert that points at this action group.
  # When no addresses are configured, the receivers block is omitted entirely
  # so the action group still exists and can be wired up later without
  # re-creating any alerts.
  dynamic "email_receiver" {
    for_each = var.alert_email_addresses
    content {
      name                    = "email-${replace(email_receiver.value, "@", "-at-")}"
      email_address           = email_receiver.value
      use_common_alert_schema = true
    }
  }

  # Optional webhook for Slack, Teams, PagerDuty, or any custom HTTPS endpoint.
  # Production deployments typically route Sev-1 alerts here for on-call paging
  # while keeping email for lower-severity warnings.
  dynamic "webhook_receiver" {
    for_each = nonsensitive(local.webhook_url_list)
    content {
      name                    = "webhook-primary"
      service_uri             = webhook_receiver.value
      use_common_alert_schema = true
    }
  }
}

# ─────────────────────────────────────────────────────────────────────────────
# Alerts
# severity 0 = Critical, 1 = Error, 2 = Warning, 3 = Informational
# Each alert is conditional on its target resource ID being non-empty so that
# disabled feature-flagged services do not produce alerts that fail validation.
# ─────────────────────────────────────────────────────────────────────────────

# Cosmos DB throttling — fires when 429 responses spike. Indicates the
# serverless throughput ceiling is being hit or a partition is hot.
resource "azurerm_monitor_metric_alert" "cosmos_throttling" {
  count               = var.cosmos_account_id != "" ? 1 : 0
  name                = "alert-cosmos-throttling"
  resource_group_name = var.resource_group_name
  scopes              = [var.cosmos_account_id]
  description         = "Cosmos DB returned more than 5 throttling (429) responses in 5 minutes."
  severity            = 1
  frequency           = "PT5M"
  window_size         = "PT5M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.DocumentDB/databaseAccounts"
    metric_name      = "TotalRequests"
    aggregation      = "Count"
    operator         = "GreaterThan"
    threshold        = 5

    dimension {
      name     = "StatusCode"
      operator = "Include"
      values   = ["429"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.main.id
  }
}

# Azure AI Search throttling — fires when queries are being rejected for
# capacity. Indicates the Search SKU needs more replicas or partitions.
resource "azurerm_monitor_metric_alert" "search_throttling" {
  count               = var.search_service_id != "" ? 1 : 0
  name                = "alert-search-throttling"
  resource_group_name = var.resource_group_name
  scopes              = [var.search_service_id]
  description         = "AI Search throttled more than 5% of queries over 5 minutes."
  severity            = 1
  frequency           = "PT5M"
  window_size         = "PT5M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.Search/searchServices"
    metric_name      = "ThrottledSearchQueriesPercentage"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 5
  }

  action {
    action_group_id = azurerm_monitor_action_group.main.id
  }
}

# Azure OpenAI server errors — fires on sustained 5xx responses from the
# OpenAI deployment. Catches quota exhaustion, regional outages, or a
# misconfigured deployment.
resource "azurerm_monitor_metric_alert" "openai_server_errors" {
  count               = var.openai_account_id != "" ? 1 : 0
  name                = "alert-openai-server-errors"
  resource_group_name = var.resource_group_name
  scopes              = [var.openai_account_id]
  description         = "Azure OpenAI returned more than 10 server errors (5xx) in 5 minutes."
  severity            = 1
  frequency           = "PT5M"
  window_size         = "PT5M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.CognitiveServices/accounts"
    metric_name      = "AzureOpenAIRequests"
    aggregation      = "Count"
    operator         = "GreaterThan"
    threshold        = 10

    dimension {
      name     = "StatusCode"
      operator = "Include"
      values   = ["5xx"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.main.id
  }
}

# Container App replica restart loop — fires when the platform restarts
# replicas more than 3 times in 10 minutes. Usually points at a startup
# crash, OOM, or readiness probe misconfiguration.
resource "azurerm_monitor_metric_alert" "container_app_restarts" {
  count               = var.container_app_id != "" ? 1 : 0
  name                = "alert-containerapp-restarts"
  resource_group_name = var.resource_group_name
  scopes              = [var.container_app_id]
  description         = "Backend Container App restarted more than 3 times in 10 minutes."
  severity            = 0
  frequency           = "PT5M"
  window_size         = "PT10M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.App/containerApps"
    metric_name      = "Restarts"
    aggregation      = "Total"
    operator         = "GreaterThan"
    threshold        = 3
  }

  action {
    action_group_id = azurerm_monitor_action_group.main.id
  }
}

# Container App HTTP 5xx rate — fires when the backend is returning sustained
# errors to clients. Complements the restart alert by catching the cases
# where the app stays up but degrades.
resource "azurerm_monitor_metric_alert" "container_app_5xx" {
  count               = var.container_app_id != "" ? 1 : 0
  name                = "alert-containerapp-5xx"
  resource_group_name = var.resource_group_name
  scopes              = [var.container_app_id]
  description         = "Backend Container App returned more than 5 HTTP 5xx responses in 5 minutes."
  severity            = 1
  frequency           = "PT5M"
  window_size         = "PT5M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.App/containerApps"
    metric_name      = "Requests"
    aggregation      = "Total"
    operator         = "GreaterThan"
    threshold        = 5

    dimension {
      name     = "statusCodeCategory"
      operator = "Include"
      values   = ["5xx"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.main.id
  }
}

# Storage queue depth — fires when any queue in the storage account holds
# more than zero messages on average over 15 minutes. The ingestion-failed
# DLQ is the primary signal; healthy queues drain to zero within minutes,
# so a non-zero average means messages are accumulating.
resource "azurerm_monitor_metric_alert" "storage_queue_depth" {
  count               = var.storage_account_id != "" ? 1 : 0
  name                = "alert-storage-queue-depth"
  resource_group_name = var.resource_group_name
  scopes              = ["${var.storage_account_id}/queueServices/default"]
  description         = "Storage queue depth is non-zero on average over 15 minutes — ingestion DLQ may be filling."
  severity            = 0
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.Storage/storageAccounts/queueServices"
    metric_name      = "QueueMessageCount"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 0
  }

  action {
    action_group_id = azurerm_monitor_action_group.main.id
  }
}
