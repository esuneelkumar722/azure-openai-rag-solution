"""
Standalone FastAPI server for testing Entra ID authentication in isolation.

Starts without any Azure services (no Search, Storage, OpenAI).
Only the auth middleware runs — validates real Entra ID JWTs, extracts
oid and groups, and returns the decoded UserContext.

Use this to verify the full MSAL → token → backend validation flow
before enabling the complete application stack.

Endpoints:
  GET  /auth_setup      — MSAL config for the React frontend (client app ID, tenant, scope)
  POST /v1/auth/verify  — Protected: returns decoded UserContext from the Bearer token

Run from app/backend/:
  uvicorn auth_test_server:app --reload --port 8000

Required env vars (add to .env or export before running):
  USE_AUTHENTICATION=true
  AZURE_TENANT_ID=<your-m365-dev-tenant-id>
  AZURE_CLIENT_APP_ID=<frontend-app-registration-client-id>
  AZURE_SERVER_APP_ID=<backend-app-registration-client-id>
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core.authentication import AuthHelper, UserContext, get_current_user
from core.config import settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    app.state.settings = settings
    if settings.use_authentication:
        app.state.auth_helper = AuthHelper(
            tenant_id=settings.azure_tenant_id,
            server_app_id=settings.azure_server_app_id,
        )
    yield


app = FastAPI(title="Auth Test Server", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AuthSetupResponse(BaseModel):
    use_authentication: bool
    client_app_id: str
    tenant_id: str
    scope: str


class TokenVerifyResponse(BaseModel):
    authenticated: bool
    user_id: str
    groups: list[str]
    message: str


class FrontendConfig(BaseModel):
    """Feature flags and config sent to the React frontend on startup."""
    use_vectors: bool = False
    use_semantic_ranker: bool = False
    use_query_rewriting: bool = False
    use_multimodal: bool = False
    use_speech_input: bool = False
    use_speech_output: bool = False
    use_chat_history_cosmos: bool = False
    use_user_upload: bool = False
    use_authentication: bool
    use_language_picker: bool = False
    use_integrated_vectorization: bool = False
    azure_client_app_id: str
    azure_tenant_id: str


@app.get("/v1/auth_setup", response_model=AuthSetupResponse)
async def auth_setup(request: Request) -> AuthSetupResponse:
    s = request.app.state.settings
    return AuthSetupResponse(
        use_authentication=s.use_authentication,
        client_app_id=s.azure_client_app_id,
        tenant_id=s.azure_tenant_id,
        scope=f"api://{s.azure_server_app_id}/access_as_user" if s.use_authentication else "",
    )


@app.get("/v1/config", response_model=FrontendConfig)
async def get_config(request: Request) -> FrontendConfig:
    s = request.app.state.settings
    return FrontendConfig(
        use_authentication=s.use_authentication,
        azure_client_app_id=s.azure_client_app_id if s.use_authentication else "",
        azure_tenant_id=s.azure_tenant_id if s.use_authentication else "",
    )


@app.post("/v1/auth/verify", response_model=TokenVerifyResponse)
async def verify_token(
    user: Annotated[UserContext, Depends(get_current_user)],
) -> TokenVerifyResponse:
    if user.user_id:
        return TokenVerifyResponse(
            authenticated=True,
            user_id=user.user_id,
            groups=user.groups,
            message="Token valid — user context extracted successfully.",
        )
    return TokenVerifyResponse(
        authenticated=False,
        user_id="",
        groups=[],
        message="No token provided or USE_AUTHENTICATION=false.",
    )
