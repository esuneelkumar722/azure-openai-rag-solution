import logging
from pathlib import Path

from api.auth import router as auth_router
from api.chat import router as chat_router
from api.config_endpoint import router as config_router
from api.content import router as content_router
from api.documents import router as documents_router
from api.feedback import router as feedback_router
from api.health import router as health_router
from api.history import router as history_router
from api.speech import router as speech_router
from api.upload import router as upload_router
from core.azure_clients import lifespan
from core.config import settings
from core.correlation import CorrelationIDMiddleware, RequestIDFilter
from core.rate_limiter import limiter
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded

_STATIC_DIR = Path(__file__).parent / "static"

logger = logging.getLogger(__name__)


async def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests. Please slow down and try again."},
        headers={"Retry-After": "60"},
    )


def create_app() -> FastAPI:
    # Disable Swagger UI and OpenAPI schema in production to avoid exposing the full
    # API surface to unauthenticated callers. Dev environment keeps /docs for convenience.
    expose_docs = settings.environment == "dev"

    app = FastAPI(
        title="Azure OpenAI RAG Solution",
        description="Enterprise RAG platform on Azure",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if expose_docs else None,
        openapi_url="/openapi.json" if expose_docs else None,
    )

    # Inject X-Request-ID into every request and propagate it through logs + OTel spans
    app.add_middleware(CorrelationIDMiddleware)

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)

    # CORS origins read from CORS_ALLOWED_ORIGINS env var (comma-separated).
    # In production the frontend is served from the same Container App URL (same origin),
    # so CORS only applies when calling the API from a different domain.
    allowed_origins = [o.strip() for o in settings.cors_allowed_origins.split(",") if o.strip()]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        # Restrict to the methods this API actually uses.
        # DELETE/PUT/PATCH are not exposed — allowing them is unnecessary surface area.
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    # Inject request_id into every log record so log lines are queryable by request.
    # Done here (after app creation) so the filter applies to all loggers the app uses.
    logging.getLogger().addFilter(RequestIDFilter())

    # ── Health endpoints — unversioned (Container Apps probes + monitoring dashboards) ──
    # These must remain stable infrastructure endpoints regardless of API version.
    app.include_router(health_router)

    # ── Versioned API routes ──────────────────────────────────────────────────────────
    # All user-facing endpoints are prefixed with /v1 so breaking changes can be
    # introduced as /v2 without forcing simultaneous migration of all clients.
    app.include_router(config_router,    prefix="/v1")
    app.include_router(auth_router,      prefix="/v1")
    app.include_router(chat_router,      prefix="/v1")
    app.include_router(content_router,   prefix="/v1")
    app.include_router(upload_router,    prefix="/v1")
    app.include_router(documents_router, prefix="/v1")
    app.include_router(feedback_router,  prefix="/v1")
    app.include_router(speech_router,    prefix="/v1")
    app.include_router(history_router,   prefix="/v1")

    # Serve the React build in production (Docker).
    # html=True → unknown paths return index.html so React Router handles client-side routing.
    if _STATIC_DIR.exists():
        app.mount("/", StaticFiles(directory=str(_STATIC_DIR), html=True), name="frontend")

    return app
