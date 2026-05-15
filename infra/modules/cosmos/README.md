# Cosmos DB Module

Creates an Azure Cosmos DB account, database, and container for conversation history persistence.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_cosmosdb_account` | Cosmos DB account (Serverless capacity, Session consistency) |
| `azurerm_cosmosdb_sql_database` | SQL database |
| `azurerm_cosmosdb_sql_container` | Container partitioned by `/session_id` |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `cosmos_account_name` | `string` | — | Globally unique account name |
| `database_name` | `string` | — | Database name (default: `chathistory`) |
| `container_name` | `string` | — | Container name (default: `conversations`) |
| `tags` | `map(string)` | — | Resource tags |
| `conversation_ttl_seconds` | `number` | `-1` | TTL for conversations (-1 = forever, 7776000 = 90 days) |

## Outputs

| Name | Description |
|------|-------------|
| `cosmos_account_name` | Account name |
| `cosmos_account_id` | Account resource ID (for RBAC role assignment) |

## Notes

- Serverless billing — no provisioned throughput, pay only for consumed RU/s
- Continuous 7-day backup enabled
- Session consistency for read-your-own-writes
- TTL is configurable on the conversations container
- Provisioned only when `use_chat_history_cosmos = true` in Terraform variables
- RBAC role assignment (`Cosmos DB Built-in Data Contributor`) is in `main.tf`
