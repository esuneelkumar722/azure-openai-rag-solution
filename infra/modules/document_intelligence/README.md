# Document Intelligence Module

Creates an Azure Document Intelligence account for parsing PDFs and other document formats.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_cognitive_account` | Document Intelligence v4 (kind: `FormRecognizer`, SKU: S0) |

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
| `endpoint` | REST endpoint |
| `account_id` | Resource ID (for RBAC role assignment) |

## Notes

- Uses `kind = "FormRecognizer"` — the Terraform provider kind name for Document Intelligence v4
- Custom subdomain required for Entra ID authentication
- The application uses the `prebuilt-layout` model for text + table + figure extraction
