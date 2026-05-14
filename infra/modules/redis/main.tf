# Azure Cache for Redis — Basic C0 tier (250 MB).
#
# Used exclusively for distributed rate-limit counters shared across all
# Container App replicas. Counter data is small (a few KB) and ephemeral, so
# the cheapest tier with no persistence or replica is fine.
#
# TLS-only (port 6380, SSL port enabled by default when enable_non_ssl_port = false).
# The connection string output uses the rediss:// scheme (double-s = TLS).
resource "azurerm_redis_cache" "main" {
  name                = var.redis_name
  resource_group_name = var.resource_group_name
  location            = var.location
  capacity            = 0         # C0 = 250 MB — more than enough for counters
  family              = "C"
  sku_name            = "Basic"   # No SLA / no replica — acceptable for rate limiting
  minimum_tls_version   = "1.2"
  non_ssl_port_enabled  = false     # force TLS (port 6380)

  redis_configuration {}

  tags = var.tags
}
