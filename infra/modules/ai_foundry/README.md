# AI Foundry Module

Creates an Azure AI Foundry Hub and Project for evaluation workflows (safety evaluation with `AdversarialSimulator`).

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_key_vault` | Key Vault required by AI Foundry Hub (RBAC-authorized) |
| `azurerm_ai_foundry` | AI Foundry Hub (parent workspace) |
| `azurerm_ai_foundry_project` | AI Foundry Project for evaluations |
| `azapi_resource` | OpenAI connection to Hub (AAD auth) |
| `azurerm_role_assignment` (×2) | Key Vault Administrator (deployer) + Secrets User (managed identity) |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `project_name` | `string` | — | Project name prefix |
| `environment` | `string` | — | Environment (dev/prod) — controls purge protection |
| `resource_token` | `string` | — | Unique suffix for naming |
| `storage_account_id` | `string` | — | Storage account for Hub |
| `app_insights_id` | `string` | — | Application Insights for Hub |
| `openai_endpoint` | `string` | — | Azure OpenAI endpoint for connection |
| `openai_account_id` | `string` | — | Azure OpenAI resource ID |
| `managed_identity_principal_id` | `string` | — | Managed identity for KV access |
| `user_object_id` | `string` | — | Deployer identity for KV admin |
| `tags` | `map(string)` | — | Resource tags |
| `deployer_ip_rules` | `list(string)` | `[]` | IPv4/CIDR ranges for Key Vault firewall |

## Outputs

| Name | Description |
|------|-------------|
| `project_name` | Used as `AZURE_AI_PROJECT_NAME` in safety evaluation |
| `hub_name` | Hub resource name |
| `hub_principal_id` | System-assigned managed identity of the Hub |
| `key_vault_id` | Key Vault resource ID |

## Notes

- Purge protection is enabled only in `prod` environment
- Uses `azapi_resource` for the OpenAI connection (no native azurerm 4.x resource)
- AAD-only authentication for all connections
