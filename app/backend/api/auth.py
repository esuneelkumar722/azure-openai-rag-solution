from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter()


class AuthSetupResponse(BaseModel):
    """MSAL configuration sent to the frontend on startup."""
    use_authentication: bool
    client_app_id: str
    tenant_id: str
    # Scope the frontend requests when acquiring tokens for the backend
    scope: str


@router.get("/auth_setup", response_model=AuthSetupResponse)
async def auth_setup(request: Request) -> AuthSetupResponse:
    """
    Returns MSAL configuration to the React frontend.
    Called once on app startup so the frontend knows whether to show the login button.
    """
    settings = request.app.state.settings
    return AuthSetupResponse(
        use_authentication=settings.use_authentication,
        client_app_id=settings.azure_client_app_id,
        tenant_id=settings.azure_tenant_id,
        scope=f"api://{settings.azure_server_app_id}/access_as_user"
        if settings.use_authentication
        else "",
    )
