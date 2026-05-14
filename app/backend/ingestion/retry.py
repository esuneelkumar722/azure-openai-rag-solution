"""Shared retry utility for Azure SDK transient errors in the ingestion pipeline."""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from typing import Any

from azure.core.exceptions import HttpResponseError, ServiceRequestError

logger = logging.getLogger(__name__)

# HTTP status codes considered transient — safe to retry
_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


async def with_retry[T](
    fn: Callable[..., Awaitable[T]],
    *args: Any,
    max_retries: int = 3,
    base_delay: float = 2.0,
    operation: str = "operation",
    **kwargs: Any,
) -> T:
    """
    Run an async callable with exponential backoff retry on transient Azure errors.

    Retries on:
      - HttpResponseError with 429/5xx status codes
      - ServiceRequestError (network-level failures)
      - openai.RateLimitError

    Raises immediately on non-transient errors (4xx except 429).
    """
    last_exc: Exception | None = None

    for attempt in range(max_retries):
        try:
            return await fn(*args, **kwargs)

        except HttpResponseError as exc:
            if exc.status_code not in _TRANSIENT_STATUS_CODES:
                raise  # non-transient — bubble up immediately
            last_exc = exc

        except ServiceRequestError as exc:
            last_exc = exc

        except Exception as exc:
            # Also catch openai.RateLimitError (same class name, different module)
            if type(exc).__name__ in ("RateLimitError", "APIConnectionError"):
                last_exc = exc
            else:
                raise

        if attempt == max_retries - 1:
            raise last_exc  # type: ignore[misc]

        # Jitter prevents thundering herd: without it, all replicas that hit a 429
        # at the same moment retry at the exact same time, causing repeated spikes.
        wait = base_delay ** (attempt + 1) + random.uniform(0, 1)
        logger.warning(
            "%s failed (attempt %d/%d), retrying in %.1fs: %s",
            operation,
            attempt + 1,
            max_retries,
            wait,
            last_exc,
        )
        await asyncio.sleep(wait)

    raise RuntimeError(f"Unreachable — {operation} exhausted retries")
