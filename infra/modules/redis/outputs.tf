output "account_id" {
  description = "Resource ID of the Redis Cache account — used to attach diagnostic settings."
  value       = azurerm_redis_cache.main.id
}

output "hostname" {
  description = "Redis hostname (*.redis.cache.windows.net)."
  value       = azurerm_redis_cache.main.hostname
}

output "tls_connection_string" {
  description = "TLS Redis URL for slowapi Limiter storage_uri. Uses rediss:// (double-s) for port 6380."
  value       = "rediss://:${azurerm_redis_cache.main.primary_access_key}@${azurerm_redis_cache.main.hostname}:6380"
  sensitive   = true
}
