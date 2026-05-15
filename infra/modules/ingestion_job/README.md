# Ingestion Job Module

Creates the event-driven document ingestion pipeline: Event Grid subscription, storage queues, and a KEDA-triggered Container Apps Job.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_storage_queue` (`ingestion_events`) | Receives BlobCreated events from Event Grid |
| `azurerm_storage_queue` (`ingestion_failed`) | Dead-letter queue for messages that exceed retry limit |
| `azurerm_eventgrid_event_subscription` | Fires on new blobs in the documents container |
| `azurerm_container_app_job` | KEDA-triggered job (azure-queue scaler) |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `container_app_environment_id` | `string` | — | Shared Container Apps Environment ID |
| `job_name` | `string` | — | Container Apps Job name |
| `registry_server` | `string` | — | ACR login server |
| `managed_identity_id` | `string` | — | Managed identity resource ID |
| `managed_identity_client_id` | `string` | — | Managed identity client ID |
| `storage_account_id` | `string` | — | Storage account resource ID |
| `storage_account_name` | `string` | — | Storage account name |
| `storage_connection_string` | `string` | — | (sensitive) Used by KEDA for queue monitoring |
| `documents_container_name` | `string` | — | Blob container name for Event Grid filter |
| `app_env_vars` | `map(string)` | — | Same env vars as the web app |
| `tags` | `map(string)` | — | Resource tags |
| `ingestion_max_retries` | `number` | `3` | Max attempts before moving to dead-letter queue |

## Outputs

| Name | Description |
|------|-------------|
| `queue_name` | Ingestion events queue name |
| `failed_queue_name` | Dead-letter queue name |
| `job_name` | Container Apps Job name |

## Notes

- Scales 0→10 instances based on queue depth (KEDA azure-queue scaler)
- 30-minute timeout per job execution
- KEDA polls the queue every 30 seconds
- 1 CPU / 2Gi memory per instance (heavier than web app for Doc Intelligence + embedding workload)
- Event Grid subscription is scoped to the documents container only
- Uses `Dockerfile.job` (single-stage Python image with PyMuPDF + queue SDK)
