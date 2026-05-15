# Content Safety Module

Creates an Azure AI Content Safety account for screening chat inputs and outputs.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_cognitive_account` | Content Safety service (kind: `ContentSafety`, SKU: S0) |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `account_name` | `string` | — | Account name |
| `tags` | `map(string)` | — | Resource tags |

## Outputs

| Name | Description |
|------|-------------|
| `endpoint` | Content Safety REST endpoint |
| `account_id` | Resource ID (for RBAC role assignment) |

## Notes

- Custom subdomain is required for Entra ID token authentication (no API keys)
- Provisioned only when `use_content_safety = true` in Terraform variables
