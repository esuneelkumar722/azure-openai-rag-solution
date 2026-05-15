# Container Registry Module

Creates an Azure Container Registry for storing Docker images.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_container_registry` | ACR with admin credentials disabled |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `registry_name` | `string` | — | Globally unique ACR name |
| `tags` | `map(string)` | — | Resource tags |
| `sku` | `string` | `"Basic"` | Basic for dev, Standard for production |

## Outputs

| Name | Description |
|------|-------------|
| `login_server` | ACR login server URL (e.g., `acrname.azurecr.io`) |
| `registry_id` | ACR resource ID |

## Notes

- Admin credentials are disabled — images are pulled via managed identity (AcrPull role)
