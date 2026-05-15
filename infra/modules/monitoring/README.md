# Monitoring Module

Creates Log Analytics, Application Insights, and diagnostic settings for all Azure services.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_log_analytics_workspace` | Central log store (PerGB2018, 30-day retention) |
| `azurerm_application_insights` | Application performance monitoring (conditional) |
| `azurerm_monitor_diagnostic_setting` (×6) | Diagnostic settings for OpenAI, Search, Storage, Doc Intelligence, Cosmos, Redis |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `log_analytics_name` | `string` | — | Log Analytics workspace name |
| `app_insights_name` | `string` | — | Application Insights name |
| `use_application_insights` | `bool` | — | Whether to create App Insights |
| `tags` | `map(string)` | — | Resource tags |
| `openai_account_id` | `string` | `""` | Empty = skip OpenAI diagnostics |
| `search_service_id` | `string` | `""` | Empty = skip Search diagnostics |
| `storage_account_blob_id` | `string` | `""` | Blob sub-resource ID |
| `document_intelligence_account_id` | `string` | `""` | Empty = skip Doc Intelligence diagnostics |
| `cosmos_account_id` | `string` | `""` | Empty = skip Cosmos diagnostics |
| `redis_account_id` | `string` | `""` | Empty = skip Redis diagnostics |

## Outputs

| Name | Description |
|------|-------------|
| `log_analytics_workspace_id` | Workspace ID |
| `app_insights_connection_string` | Connection string (sensitive) |
| `app_insights_id` | Resource ID (required by AI Foundry Hub) |

## Notes

- All diagnostic settings are conditional on resource IDs being non-empty
- App Insights is conditional on `use_application_insights` flag
- Covers 6 different Azure services with appropriate log categories per service
- Cosmos: DataPlaneRequests + QueryRuntimeStatistics
- Redis: metrics only (Basic C0 SKU has no log categories)
- OpenAI: Audit + RequestResponse logs
