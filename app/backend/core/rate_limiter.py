"""
Per-user rate limiting using slowapi (built on the `limits` library).

Key function prefers the Entra ID object ID (oid) over client IP so that
users behind a corporate NAT or shared proxy don't compete for the same bucket.
Full JWT validation still happens in core/authentication.py — here we only
decode (without verifying the signature) to extract the oid as a stable key.

Storage backend selection (controlled by REDIS_URL env var):
  - REDIS_URL set   → shared Redis counters via Azure Cache for Redis (TLS port 6380).
                      All Container App replicas see the same counter per user.
                      Rate limit is exact regardless of replica count.
  - REDIS_URL empty → per-process MemoryStorage (default).
                      Each replica tracks its own counters independently.
                      Users can slightly exceed the limit when requests spread
                      across replicas, but runaway abuse is still prevented.

To enable Redis, set use_redis_rate_limit=true in Terraform (provisions the cache
and injects REDIS_URL as a Container App secret). Requires limits[redis] installed.
"""

import logging

import jwt
from core.config import settings
from fastapi import Request
from slowapi import Limiter

logger = logging.getLogger(__name__)


def _rate_limit_key(request: Request) -> str:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        try:
            payload = jwt.decode(auth[7:], options={"verify_signature": False})
            if oid := payload.get("oid"):
                return f"user:{oid}"
        except jwt.PyJWTError:
            pass

    client = request.client
    return f"ip:{client.host if client else 'unknown'}"


def _build_limiter() -> Limiter:
    """Construct the Limiter with Redis or MemoryStorage based on REDIS_URL."""
    if settings.redis_url:
        try:
            import redis  # noqa: F401 — validates the redis package is installed
        except ImportError as exc:
            raise RuntimeError(
                "REDIS_URL is configured but the 'redis' package is not installed. "
                "Add 'limits[redis]>=3.8.0' to your dependencies and rebuild the image."
            ) from exc
        logger.info(
            "Rate limiter: Redis backend — counters shared across all replicas."
        )
        return Limiter(key_func=_rate_limit_key, storage_uri=settings.redis_url)

    logger.warning(
        "Rate limiter: per-process MemoryStorage. "
        "Each Container App replica tracks its own counters independently. "
        "Set use_redis_rate_limit=true in Terraform for strict multi-replica enforcement."
    )
    return Limiter(key_func=_rate_limit_key)


limiter = _build_limiter()

# Resolved once at import time from Settings so limits are tunable via env vars
# (RATE_LIMIT_CHAT / RATE_LIMIT_UPLOAD) without a code change.
CHAT_RATE_LIMIT: str = settings.rate_limit_chat
UPLOAD_RATE_LIMIT: str = settings.rate_limit_upload
