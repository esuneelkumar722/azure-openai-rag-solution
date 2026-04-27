# ─────────────────────────────────────────────────────────────────────────────
# Storage Queue — receives BlobCreated events from Event Grid.
# KEDA monitors this queue and triggers a new job instance per message.
# ─────────────────────────────────────────────────────────────────────────────
resource "azurerm_storage_queue" "ingestion_events" {
  name                 = "ingestion-events"
  storage_account_name = var.storage_account_name
}

# ─────────────────────────────────────────────────────────────────────────────
# Event Grid subscription — fires on every new blob in the documents container.
# Delivers to the storage queue so KEDA can trigger the job.
# ─────────────────────────────────────────────────────────────────────────────
resource "azurerm_eventgrid_event_subscription" "blob_created" {
  name  = "ingestion-blob-created"
  scope = var.storage_account_id

  included_event_types = ["Microsoft.Storage.BlobCreated"]

  # Only trigger for files dropped into the documents container — not images
  subject_filter {
    subject_begins_with = "/blobServices/default/containers/${var.documents_container_name}/"
    case_sensitive       = false
  }

  storage_queue_endpoint {
    storage_account_id = var.storage_account_id
    queue_name         = azurerm_storage_queue.ingestion_events.name
  }
}

# ─────────────────────────────────────────────────────────────────────────────
# Container Apps Job — runs job_runner.py for each BlobCreated event.
#
# KEDA trigger (azure-queue scaler):
#   - Polls the storage queue every 30 seconds
#   - Starts a new job instance for every message (queueLength = "1")
#   - Up to 10 parallel instances for concurrent ingestion
#   - Scales to 0 when queue is empty (no cost when idle)
#
# The job container uses the same Docker image base as the web app, but runs
# Dockerfile.job (Python only, no frontend build).
# ─────────────────────────────────────────────────────────────────────────────
resource "azurerm_container_app_job" "ingestion" {
  name                         = var.job_name
  resource_group_name          = var.resource_group_name
  location                     = var.location
  container_app_environment_id = var.container_app_environment_id
  tags                         = var.tags

  # 30-minute timeout per job instance — large PDFs with Doc Intelligence can
  # take several minutes; this gives ample headroom.
  replica_timeout_in_seconds = 1800

  event_trigger_config {
    parallelism              = 1
    replica_completion_count = 1

    scale {
      min_executions              = 0   # scales to zero — zero cost when idle
      max_executions              = 10  # up to 10 files processed in parallel
      polling_interval_in_seconds = 30

      rules {
        name             = "azure-queue-trigger"
        custom_rule_type = "azure-queue"

        metadata = {
          queueName   = azurerm_storage_queue.ingestion_events.name
          queueLength = "1"           # one job per message
          accountName = var.storage_account_name
          cloud       = "AzurePublicCloud"
        }

        # KEDA uses the connection string only to POLL queue length.
        # The job container itself uses DefaultAzureCredential (managed identity)
        # for all actual Azure SDK operations.
        authentication {
          trigger_parameter = "connection"
          secret_name       = "storage-connection"
        }
      }
    }
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [var.managed_identity_id]
  }

  registry {
    server   = var.registry_server
    identity = var.managed_identity_id
  }

  template {
    container {
      name   = "ingestion-job"
      # Placeholder image for initial Terraform apply — the real ingestion-job image
      # does not exist in ACR until GitHub Actions builds and pushes it.
      # After the first CI/CD run, the job is updated to use the real image automatically.
      image  = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
      cpu    = 1.0    # more CPU than the web app — Doc Intelligence + embedding is compute-heavy
      memory = "2Gi"

      env {
        name  = "AZURE_CLIENT_ID"
        value = var.managed_identity_client_id
      }

      env {
        name  = "INGESTION_QUEUE_NAME"
        value = azurerm_storage_queue.ingestion_events.name
      }

      dynamic "env" {
        for_each = var.app_env_vars
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }

  secret {
    name  = "storage-connection"
    value = var.storage_connection_string
  }
}
