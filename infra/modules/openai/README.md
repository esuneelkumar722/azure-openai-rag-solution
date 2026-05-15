# OpenAI Module

Creates an Azure OpenAI account with chat and embedding model deployments.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_cognitive_account` | Azure OpenAI account (S0, custom subdomain) |
| `azurerm_cognitive_deployment` (`chat`) | Chat model deployment (Standard SKU) |
| `azurerm_cognitive_deployment` (`embedding`) | Embedding model deployment (Standard SKU) |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `openai_account_name` | `string` | — | Account name |
| `chat_model` | `string` | — | Chat model name (e.g., `gpt-5.1`) |
| `chat_model_version` | `string` | — | Chat model version |
| `chat_capacity` | `number` | — | Chat deployment capacity (TPM in thousands) |
| `embedding_model` | `string` | — | Embedding model name (e.g., `text-embedding-3-large`) |
| `embedding_model_version` | `string` | — | Embedding model version |
| `embedding_capacity` | `number` | — | Embedding deployment capacity (TPM in thousands) |
| `tags` | `map(string)` | — | Resource tags |

## Outputs

| Name | Description |
|------|-------------|
| `endpoint` | Custom subdomain endpoint (`https://<name>.openai.azure.com/`) |
| `account_id` | Account resource ID (for RBAC role assignment) |

## Notes

- Custom subdomain is required for managed-identity (token-based) authentication
- Both chat and embedding models deployed as Standard SKU (pay-per-use)
