"""
Per-user rate limiting using slowapi (built on the `limits` library).

Key function prefers the Entra ID object ID (oid) over client IP so that
users behind a corporate NAT or shared proxy don't compete for the same bucket.
Full JWT validation still happens in core/authentication.py — here we only
decode (without verifying the signature) to extract the oid as a stable key.

NOTE: The default MemoryStorage backend is per-process. If Container Apps
scales to multiple replicas, each instance tracks its own counters independently.
Swap `Limiter()` to `Limiter(storage_uri="redis://...")` to share state across
replicas when horizontal scaling requires strict per-user enforcement.
"""

import jwt
from fastapi import Request
from slowapi import Limiter

from core.config import settings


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


limiter = Limiter(key_func=_rate_limit_key)

# Resolved once at import time from Settings so limits are tunable via env vars
# (RATE_LIMIT_CHAT / RATE_LIMIT_UPLOAD) without a code change.
CHAT_RATE_LIMIT: str = settings.rate_limit_chat
UPLOAD_RATE_LIMIT: str = settings.rate_limit_upload
