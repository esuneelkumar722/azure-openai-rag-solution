"""
Correlation ID — attaches a request-scoped ID to every log line and OTel span.

Every HTTP request gets a unique X-Request-ID:
  - The client may supply one in the request header (useful for client-side correlation)
  - If absent, the middleware generates one: req-{8 hex chars}
  - Client-supplied IDs are capped at 128 characters and restricted to safe characters

The ID flows through the system via a context variable so it is available to:
  - Log records (via RequestIDFilter) -- queryable in Application Insights
  - OpenTelemetry spans (set_attribute) -- visible in distributed trace views
  - The HTTP response header -- clients can include it in bug reports

Usage in Application Insights:
  traces | where customDimensions.request_id == "req-a1b2c3d4"
  -- returns every log line and span for that specific request
"""

import logging
import re
import uuid
from contextvars import ContextVar

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

_request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

# Client-supplied IDs longer than this are replaced with a generated ID.
_MAX_REQUEST_ID_LENGTH = 128

# Only allow alphanumeric, hyphens, underscores, and dots -- prevents log
# injection and keeps IDs safe for HTTP headers and KQL queries.
_SAFE_ID_PATTERN = re.compile(r"^[a-zA-Z0-9._-]+$")


def get_request_id() -> str:
    """Returns the request ID for the current async context."""
    return _request_id_var.get("-")


class RequestIDFilter(logging.Filter):
    """
    Injects request_id into every log record so log lines are queryable by request.
    Add to the root logger once at startup (see core/azure_clients.py lifespan).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id_var.get("-")
        return True


class CorrelationIDMiddleware(BaseHTTPMiddleware):
    """
    Reads or generates X-Request-ID for each request:
      - Reads client-supplied X-Request-ID header when present
      - Generates req-{uuid4 hex[:8]} when absent
    Sets the ID in:
      - The async context variable (accessible everywhere in this request's call stack)
      - The current OTel span (queryable in App Insights distributed traces)
      - The HTTP response header (so clients can log it for support requests)
    """

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next) -> Response:
        client_id = request.headers.get("X-Request-ID", "")
        if (
            client_id
            and len(client_id) <= _MAX_REQUEST_ID_LENGTH
            and _SAFE_ID_PATTERN.match(client_id)
        ):
            request_id = client_id
        else:
            request_id = f"req-{uuid.uuid4().hex[:8]}"
        _request_id_var.set(request_id)

        # Attach to the active OTel span — makes the ID queryable in App Insights
        # distributed traces without needing to parse log messages.
        try:
            from opentelemetry import trace
            span = trace.get_current_span()
            if span.is_recording():
                span.set_attribute("request_id", request_id)
        except Exception:
            pass  # OTel not configured (local dev without App Insights)

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
