# Storage Module

Creates an Azure Storage account with blob containers for documents and extracted images.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_storage_account` | Storage account (Standard tier, TLS 1.2, HTTPS-only) |
| `azurerm_storage_container` (`documents`) | Private blob container for uploaded documents |
| `azurerm_storage_container` (`images`) | Private blob container for extracted figure images |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `storage_account_name` | `string` | — | Globally unique account name |
| `documents_container_name` | `string` | — | Name of the documents blob container |
| `images_container_name` | `string` | — | Name of the images blob container |
| `tags` | `map(string)` | — | Resource tags |
| `replication_type` | `string` | `"LRS"` | Replication type (LRS for dev, ZRS for production) |

## Outputs

| Name | Description |
|------|-------------|
| `storage_account_name` | Account name |
| `storage_account_id` | Account resource ID (for RBAC, diagnostics, private endpoint) |
| `primary_connection_string` | Connection string (sensitive) — used by KEDA queue scaler |

## Notes

- Public blob access disabled
- HTTPS-only + TLS 1.2 enforced
- Two containers: `documents` (uploaded files) and `document-images` (extracted figures for multimodal)
- Connection string is used only by the KEDA scaler; the application uses managed identity
