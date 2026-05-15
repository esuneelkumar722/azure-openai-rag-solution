# Container Apps Module

Creates the Container Apps environment, backend application, managed identity, and GitHub OIDC federation for CI/CD.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_user_assigned_identity` | Managed identity for the app + CI/CD |
| `azurerm_federated_identity_credential` (×3) | GitHub OIDC for `main` branch, pull requests, and `production` environment |
| `azurerm_role_assignment` | Contributor role on resource group |
| `azurerm_container_app_environment` | Shared Container Apps Environment (optional VNet) |
| `azurerm_container_app` | Backend application (multiple revision mode) |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `environment_name` | `string` | — | Container Apps Environment name |
| `app_name` | `string` | — | Container App name |
| `managed_identity_name` | `string` | — | Managed identity name |
| `log_analytics_workspace_id` | `string` | — | Log Analytics workspace for environment |
| `container_registry_server` | `string` | — | ACR login server URL |
| `container_registry_id` | `string` | — | ACR resource ID (for AcrPull role) |
| `container_cpu` | `number` | — | CPU cores per replica |
| `container_memory` | `string` | — | Memory per replica (e.g., `"1Gi"`) |
| `app_env_vars` | `map(string)` | — | Environment variables injected into Container App |
| `tags` | `map(string)` | — | Resource tags |
| `github_repo` | `string` | `"esuneelkumar722/azure-openai-rag-solution"` | GitHub repo for OIDC federation |
| `resource_group_id` | `string` | — | Resource group ID for Contributor role |
| `redis_url` | `string` | `""` | TLS Redis URL (sensitive); empty = MemoryStorage |
| `infrastructure_subnet_id` | `string` | `null` | Subnet for VNet integration; null = Azure-managed |
| `container_min_replicas` | `number` | `1` | Minimum replicas (1 = no cold starts) |
| `container_max_replicas` | `number` | `5` | Maximum replicas |
| `scale_concurrent_requests` | `number` | `10` | Concurrent requests per replica before scale-out |

## Outputs

| Name | Description |
|------|-------------|
| `app_url` | HTTPS URL of the backend app |
| `app_name` | Container App name |
| `app_id` | Resource ID (for Azure Monitor alerts) |
| `environment_id` | Shared environment ID (used by ingestion job) |
| `managed_identity_id` | User-assigned identity resource ID |
| `managed_identity_principal_id` | Principal ID for RBAC assignments |
| `managed_identity_client_id` | Client ID for DefaultAzureCredential |

## Notes

- Multiple revision mode enables traffic splitting for blue-green deployments
- Startup, liveness, and readiness probes are configured on health endpoints
- Redis URL is stored as a Container App secret (not exposed in env vars)
- ACR pull uses managed identity (no admin credentials)
- HTTP concurrency-based scale rule for autoscaling
