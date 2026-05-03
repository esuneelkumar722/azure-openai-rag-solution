"""
Unit tests for core/rate_limiter.py.

Tests the _rate_limit_key() function that determines the bucket key for
each request. No Azure services or network calls are needed.
"""

import base64
import json
from unittest.mock import MagicMock

import pytest
from core.rate_limiter import _rate_limit_key


def _make_request(auth_header: str = "", client_host: str = "1.2.3.4") -> MagicMock:
    """Build a minimal mock Request object."""
    request = MagicMock()
    request.headers = {"Authorization": auth_header} if auth_header else {}
    request.client = MagicMock()
    request.client.host = client_host
    return request


def _make_jwt(payload: dict) -> str:
    """Build a minimal unsigned JWT (header.payload.signature) for testing."""
    def _b64(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    header = _b64({"alg": "RS256", "typ": "JWT"})
    body = _b64(payload)
    return f"{header}.{body}.fakesig"


def test_returns_user_bucket_for_valid_jwt_with_oid():
    """A valid JWT containing 'oid' should produce a user:<oid> bucket key."""
    token = _make_jwt({"oid": "user-abc-123", "sub": "user@example.com"})
    request = _make_request(auth_header=f"Bearer {token}")

    key = _rate_limit_key(request)

    assert key == "user:user-abc-123"


def test_falls_back_to_ip_when_no_auth_header():
    """A request with no Authorization header should use the client IP."""
    request = _make_request(client_host="10.0.0.5")

    key = _rate_limit_key(request)

    assert key == "ip:10.0.0.5"


def test_falls_back_to_ip_when_bearer_has_no_oid():
    """A JWT without an 'oid' claim should fall back to IP."""
    token = _make_jwt({"sub": "user@example.com"})  # no 'oid'
    request = _make_request(auth_header=f"Bearer {token}", client_host="192.168.1.1")

    key = _rate_limit_key(request)

    assert key == "ip:192.168.1.1"


def test_falls_back_to_ip_when_token_is_malformed():
    """A malformed (non-JWT) Authorization header should fall back to IP."""
    request = _make_request(auth_header="Bearer not-a-valid-jwt", client_host="172.16.0.1")

    key = _rate_limit_key(request)

    assert key == "ip:172.16.0.1"


def test_falls_back_to_ip_for_non_bearer_scheme():
    """A non-Bearer auth scheme (e.g., Basic) should fall back to IP."""
    request = _make_request(auth_header="Basic dXNlcjpwYXNz", client_host="10.1.2.3")

    key = _rate_limit_key(request)

    assert key == "ip:10.1.2.3"


def test_unknown_client_when_no_client():
    """When request.client is None (unusual proxy config), key uses 'unknown'."""
    request = _make_request()
    request.client = None

    key = _rate_limit_key(request)

    assert key == "ip:unknown"
