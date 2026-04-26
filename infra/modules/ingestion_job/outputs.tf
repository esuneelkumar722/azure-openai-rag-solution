output "queue_name" {
  value = azurerm_storage_queue.ingestion_events.name
}

output "job_name" {
  value = azurerm_container_app_job.ingestion.name
}
