"""
Three-tier health check API used by Container Apps probes and monitoring dashboards.

  GET /health/live   — liveness probe
      Always returns 200 if the Python process is running.
      Container Apps restarts the container only if this fails.
      Does NOT check Azure service dependencies — a transient Search outage
      should not cause the container to restart.

  GET /health/ready  — readiness probe
      Returns 200 when all critical Azure services are reachable.
      Returns 503 (with detail) when any dependency is down.
      Container Apps removes the instance from load balancing on 503,
      stopping traffic from routing to a broken instance.

  GET /health        — detailed status (monitoring dashboards / manual checks)
      Always returns 200 with a JSON body listing every check result.
      Use this endpoint in Application Insights / Grafana, not in probes.

Probe configuration lives in infra/modules/container_apps/main.tf.
"""

import asyncio
import logging
from datetime import UTC, datetime

from core.config import settings
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter()
logger = logging.getLogger(__name__)

VERSION = "0.1.0"

# Checks must complete within this budget so probes don't time out.
_CHECK_TIMEOUT_SECONDS = 5.0


# ── Internal check helpers ────────────────────────────────────────────────────

async def _check_search(request: Request) -> str:
    """Verify Azure AI Search is reachable by fetching the index definition."""
    index_client = getattr(request.app.state, "index_client", None)
    if index_client is None:
        return "not_initialised"
    try:
        await asyncio.wait_for(
            index_client.get_index(settings.azure_search_index_name),
            timeout=_CHECK_TIMEOUT_SECONDS,
        )
        return "ok"
    except TimeoutError:
        return "timeout"
    except Exception as exc:
        logger.warning("Health check — Search error: %s", exc)
        return f"error: {type(exc).__name__}"


async def _check_storage(request: Request) -> str:
    """Verify Blob Storage is reachable by fetching the documents container properties."""
    blob_client = getattr(request.app.state, "blob_client", None)
    if blob_client is None:
        return "not_initialised"
    try:
        container = blob_client.get_container_client(settings.azure_storage_container)
        await asyncio.wait_for(
            container.get_container_properties(),
            timeout=_CHECK_TIMEOUT_SECONDS,
        )
        return "ok"
    except TimeoutError:
        return "timeout"
    except Exception as exc:
        logger.warning("Health check — Storage error: %s", exc)
        return f"error: {type(exc).__name__}"


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/health/live", include_in_schema=False)
async def liveness() -> JSONResponse:
    """
    Liveness probe — Container Apps restarts the pod if this returns non-2xx.
    Only checks that the process is alive; never checks Azure dependencies.
    """
    return JSONResponse({"status": "alive", "version": VERSION})


@router.get("/health/ready")
async def readiness(request: Request) -> JSONResponse:
    """
    Readiness probe — Container Apps stops routing traffic if this returns 503.
    Checks Azure AI Search and Blob Storage in parallel.
    Returns 200 when all critical dependencies are reachable, 503 otherwise.
    """
    search_status, storage_status = await asyncio.gather(
        _check_search(request),
        _check_storage(request),
    )

    all_ok = search_status == "ok" and storage_status == "ok"
    status_code = 200 if all_ok else 503

    body = {
        "status": "ready" if all_ok else "not_ready",
        "checks": {
            "search": search_status,
            "storage": storage_status,
        },
    }
    if not all_ok:
        logger.error(
            "Readiness probe failed — search=%s storage=%s", search_status, storage_status
        )
    return JSONResponse(body, status_code=status_code)


@router.get("/health")
async def health_detail(request: Request) -> JSONResponse:
    """
    Detailed health status for monitoring dashboards (Application Insights, Grafana).
    Always returns HTTP 200 — use the checks.*.status fields to determine health.
    Not used by Container Apps probes (those use /health/live and /health/ready).
    """
    search_status, storage_status = await asyncio.gather(
        _check_search(request),
        _check_storage(request),
    )

    all_ok = search_status == "ok" and storage_status == "ok"
    overall = "healthy" if all_ok else "degraded"

    # Reflect Redis rate-limit backend in status so operators can verify configuration.
    rate_limit_backend = "redis" if settings.redis_url else "memory"

    return JSONResponse({
        "status": overall,
        "version": VERSION,
        "timestamp": datetime.now(UTC).isoformat(),
        "rate_limit_backend": rate_limit_backend,
        "checks": {
            "search": search_status,
            "storage": storage_status,
        },
        "feature_flags": {
            "use_semantic_ranker":    settings.use_semantic_ranker,
            "use_query_rewriting":    settings.use_query_rewriting,
            "use_semantic_cache":     settings.use_semantic_cache,
            "use_content_safety":     settings.use_content_safety,
            "use_authentication":     settings.use_authentication,
            "use_chat_history_cosmos": settings.use_chat_history_cosmos,
        },
    })
