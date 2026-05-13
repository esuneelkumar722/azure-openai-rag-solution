output "queue_name" {
  value = azurerm_storage_queue.ingestion_events.name
}

output "failed_queue_name" {
  description = "Name of the dead-letter queue for messages that exceeded max retries."
  value       = azurerm_storage_queue.ingestion_failed.name
}

output "job_name" {
  value = azurerm_container_app_job.ingestion.name
}
