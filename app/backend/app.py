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
from core.rate_limiter import limiter
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded

_STATIC_DIR = Path(__file__).parent / "static"


async def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests. Please slow down and try again."},
        headers={"Retry-After": "60"},
    )


def create_app() -> FastAPI:
    app = FastAPI(
        title="Azure OpenAI RAG Solution",
        description="Enterprise RAG platform on Azure",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)

    # CORS origins read from CORS_ALLOWED_ORIGINS env var (comma-separated).
    # In production the frontend is served from the same Container App URL (same origin),
    # so CORS only applies when calling the API from a different domain.
    # Local development: http://localhost:5173 (Vite dev server).
    allowed_origins = [o.strip() for o in settings.cors_allowed_origins.split(",") if o.strip()]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # API routes — must all be registered before the static files mount
    app.include_router(health_router)
    app.include_router(config_router)
    app.include_router(auth_router)
    app.include_router(chat_router)
    app.include_router(content_router)
    app.include_router(upload_router)
    app.include_router(documents_router)
    app.include_router(feedback_router)
    app.include_router(speech_router)
    app.include_router(history_router)

    # Serve the React build in production (Docker).
    # html=True → unknown paths return index.html so React Router handles client-side routing.
    if _STATIC_DIR.exists():
        app.mount("/", StaticFiles(directory=str(_STATIC_DIR), html=True), name="frontend")

    return app
