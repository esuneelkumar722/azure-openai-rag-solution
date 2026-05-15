# Alerts Module

Creates Azure Monitor metric alert rules for key infrastructure health signals.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_monitor_action_group` | Email + optional webhook notifications |
| `azurerm_monitor_metric_alert` (×6) | Conditional alerts for Cosmos throttling, Search throttling, OpenAI 5xx, Container App restarts, Container App 5xx, Storage queue depth |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `resource_group_id` | `string` | — | Resource group ID |
| `location` | `string` | — | Azure region |
| `tags` | `map(string)` | — | Resource tags |
| `action_group_name` | `string` | — | Short name for action group (max 12 chars) |
| `alert_email_addresses` | `list(string)` | `[]` | Email recipients |
| `alert_webhook_url` | `string` | `""` | Webhook URL (sensitive); empty = disabled |
| `openai_account_id` | `string` | `""` | Empty = skip OpenAI alerts |
| `search_service_id` | `string` | `""` | Empty = skip Search alerts |
| `container_app_id` | `string` | `""` | Empty = skip Container App alerts |
| `cosmos_account_id` | `string` | `""` | Empty = skip Cosmos alerts |
| `storage_account_id` | `string` | `""` | Empty = skip storage alerts |

## Outputs

| Name | Description |
|------|-------------|
| `action_group_id` | Resource ID of the action group |

## Notes

- All alerts are conditional — pass an empty resource ID to skip alerts for that service
- Severity levels: restart loop and queue depth are Sev 0 (Critical); others Sev 1 (Error)
