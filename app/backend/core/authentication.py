"""
Entra ID (Azure AD) authentication for the RAG backend.

When USE_AUTHENTICATION=true:
  - The frontend uses MSAL.js to obtain a JWT access token from Entra ID.
  - Every API request includes: Authorization: Bearer <token>
  - This module validates that token using Entra ID's public JWKS keys.
  - The user's stable object ID (oid claim) is extracted and used as user_id.

When USE_AUTHENTICATION=false (default):
  - No token is required.
  - user_id is empty string — all documents are treated as shared.
"""

import logging
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)


class AuthenticationError(Exception):
    pass


class AuthHelper:
    """Validates Entra ID JWT access tokens using the tenant's public JWKS endpoint."""

    def __init__(self, tenant_id: str, server_app_id: str) -> None:
        self._tenant_id = tenant_id
        self._server_app_id = server_app_id
        # PyJWT's PyJWKClient fetches and caches the signing keys from Entra ID.
        # Keys are refreshed automatically when a new key ID is encountered.
        self._jwks_client = jwt.PyJWKClient(
            f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys",
            cache_keys=True,
        )

    def get_user_id(self, token: str) -> str:
        """Validates the token and returns the user's stable object ID (oid claim)."""
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self._server_app_id,
                options={"verify_exp": True},
            )
            # oid is the stable, immutable object ID for the user in the tenant
            user_id = payload.get("oid", "")
            if not user_id:
                raise AuthenticationError("Token missing 'oid' claim")
            return user_id
        except jwt.ExpiredSignatureError:
            raise AuthenticationError("Token has expired")
        except jwt.InvalidAudienceError:
            raise AuthenticationError("Token audience does not match server app ID")
        except jwt.PyJWTError as exc:
            raise AuthenticationError(f"Token validation failed: {exc}")


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
) -> str:
    """
    FastAPI dependency — returns the authenticated user's ID.

    USE_AUTHENTICATION=false:          always returns "" (anonymous guest).
    USE_AUTHENTICATION=true:
      - Token present and valid:       returns oid from token.
      - Token missing or invalid:
          ENABLE_UNAUTHENTICATED_ACCESS=true  → returns "" (anonymous allowed).
          ENABLE_UNAUTHENTICATED_ACCESS=false → raises 401.
    """
    settings = request.app.state.settings

    if not settings.use_authentication:
        return ""

    if credentials is None:
        # No token supplied — check if anonymous access is permitted
        if settings.enable_unauthenticated_access:
            return ""
        raise HTTPException(status_code=401, detail="Authorization header required")

    auth_helper: AuthHelper = request.app.state.auth_helper
    try:
        return auth_helper.get_user_id(credentials.credentials)
    except AuthenticationError as exc:
        # Invalid / expired token — honour the unauthenticated access flag
        if settings.enable_unauthenticated_access:
            logger.warning("Token validation failed, falling back to anonymous: %s", exc)
            return ""
        raise HTTPException(status_code=401, detail=str(exc))
