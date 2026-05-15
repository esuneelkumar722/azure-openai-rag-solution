# Search Module

Creates an Azure AI Search service for hybrid (BM25 + vector) document retrieval.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_search_service` | Azure AI Search with semantic search enabled |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `search_service_name` | `string` | — | Search service name |
| `sku` | `string` | — | SKU tier (e.g., `standard` — required for semantic ranker) |
| `tags` | `map(string)` | — | Resource tags |

## Outputs

| Name | Description |
|------|-------------|
| `endpoint` | Search endpoint URL |
| `search_service_id` | Resource ID (for RBAC, diagnostics, and private endpoint) |

## Notes

- `local_authentication_enabled = false` — API key auth disabled, managed identity only
- Free semantic search SKU included (1,000 queries/month)
- Standard tier or higher required for semantic ranker capability
