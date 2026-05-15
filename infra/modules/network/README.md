# Network Module

Creates a VNet with private endpoints for Azure OpenAI, AI Search, and Blob Storage.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_virtual_network` | VNet `10.0.0.0/16` |
| `azurerm_subnet` (`container_apps`) | `10.0.0.0/23` — delegated to Container Apps |
| `azurerm_subnet` (`private_endpoints`) | `10.0.2.0/24` — hosts all private endpoints |
| `azurerm_private_dns_zone` (×3) | DNS zones for `privatelink.openai.azure.com`, `.search.windows.net`, `.blob.core.windows.net` |
| `azurerm_private_dns_zone_virtual_network_link` (×3) | Links DNS zones to VNet |
| `azurerm_private_endpoint` (×3) | Private endpoints for OpenAI, Search, Storage |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `vnet_name` | `string` | — | VNet name |
| `tags` | `map(string)` | — | Resource tags |
| `openai_account_id` | `string` | — | OpenAI resource ID (PE target) |
| `search_service_id` | `string` | — | Search resource ID (PE target) |
| `storage_account_id` | `string` | — | Storage resource ID (PE target) |

## Outputs

| Name | Description |
|------|-------------|
| `container_apps_subnet_id` | Subnet ID for Container Apps Environment |
| `vnet_id` | VNet resource ID |

## Notes

- Provisioned only when `use_private_endpoints = true`
- Container Apps subnet uses `/23` for sufficient IP headroom
- DNS zones auto-resolve to private IPs within the VNet
- 3 private endpoints cover the primary data-plane services (OpenAI, Search, Storage)
