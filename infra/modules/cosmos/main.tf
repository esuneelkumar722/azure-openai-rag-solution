resource "azurerm_cosmosdb_account" "main" {
  name                = var.cosmos_account_name
  location            = var.location
  resource_group_name = var.resource_group_name
  offer_type          = "Standard"
  kind                = "GlobalDocumentDB"

  # Serverless billing — only pay per request, no minimum cost for a portfolio project
  capabilities {
    name = "EnableServerless"
  }

  consistency_policy {
    consistency_level = "Session"
  }

  geo_location {
    location          = var.location
    failover_priority = 0
  }

  # Continuous7Days is included in the Cosmos price (no add-on cost) and gives
  # second-level point-in-time restore for the last 7 days. The default
  # periodic policy only retains 8 hours and restores at 4-hour granularity,
  # which is too coarse to recover from an accidentally-deleted conversation.
  backup {
    type = "Continuous"
    tier = "Continuous7Days"
  }

  tags = var.tags
}

resource "azurerm_cosmosdb_sql_database" "main" {
  name                = var.database_name
  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.main.name
}

resource "azurerm_cosmosdb_sql_container" "conversations" {
  name                = var.container_name
  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.main.name
  database_name       = azurerm_cosmosdb_sql_database.main.name
  partition_key_paths = ["/session_id"]

  # TTL in seconds. -1 = off (items live forever), > 0 = auto-delete after N seconds.
  # 90 days keeps conversations accessible for evaluation and audit while preventing
  # unbounded growth. Individual items can override with their own "ttl" field.
  default_ttl = var.conversation_ttl_seconds
}
