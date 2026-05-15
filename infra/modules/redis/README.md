# Redis Module

Creates an Azure Cache for Redis instance for distributed rate-limit counters.

## Resources Created

| Resource | Purpose |
|----------|---------|
| `azurerm_redis_cache` | Azure Cache for Redis (Basic C0, TLS-only) |

## Variables

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `redis_name` | `string` | — | Globally unique Redis cache name |
| `resource_group_name` | `string` | — | Resource group name |
| `location` | `string` | — | Azure region |
| `tags` | `map(string)` | `{}` | Resource tags |

## Outputs

| Name | Description |
|------|-------------|
| `account_id` | Resource ID (for diagnostic settings) |
| `hostname` | Redis hostname (`*.redis.cache.windows.net`) |
| `tls_connection_string` | `rediss://` URL (sensitive) for rate limiter storage backend |

## Notes

- Basic C0 (250 MB) — cheapest tier, sufficient for rate-limit counters
- TLS 1.2 enforced, non-SSL port disabled
- No SLA/replica (acceptable for non-critical rate limiting — falls back to in-memory on failure)
- Provisioned only when `use_redis_rate_limit = true`
