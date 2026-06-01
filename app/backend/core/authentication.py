"""
Entra ID (Azure AD) authentication for the RAG backend.

TOKEN FLOW:
  The frontend (MSAL.js) obtains a JWT access token from Entra ID.
  Every API request includes: Authorization: Bearer <token>
  This module validates that token using Entra ID's public JWKS keys.

WHAT WE EXTRACT FROM THE TOKEN:
  - oid  (object ID)  — stable, immutable user identifier → used as user_id
  - groups            — list of Azure AD group IDs the user belongs to
                        Required for group-based document ACL.
                        Only present when the app registration has
                        "groupMembershipClaims": "SecurityGroup" or "All".

GROUP-BASED ACL:
  Documents can be restricted to specific Azure AD groups.
  A user can see a document if:
    1. The document is shared (user_id = "" AND groups = [])
    2. The document belongs to this user (doc.user_id = oid)
    3. The user is in one of the document's allowed groups (doc.groups contains user's group)
  This mirrors how Microsoft's reference implementation handles access control.

  NOTE: If a user is in more than 200 groups, Entra ID does NOT include the
  groups claim in the JWT (Graph API overage). In that case the groups list will
  be empty and only user_id-level ACL applies. To handle overage properly, call
  the Microsoft Graph API with the user's token — a future enhancement.

WHEN USE_AUTHENTICATION=false (default):
  No token is required. user_id = "" and groups = [].
  All documents are treated as shared — accessible to everyone.
"""

import logging
from dataclasses import dataclass, field
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)


@dataclass
class UserContext:
    """
    Carries everything we know about the authenticated caller.
    Passed through the RAG pipeline so retrieval can apply group-based ACL.
    """
    user_id: str = ""
    groups: list[str] = field(default_factory=list)

    @property
    def is_anonymous(self) -> bool:
        return not self.user_id


class AuthenticationError(Exception):
    pass


class AuthHelper:
    """Validates Entra ID JWT access tokens using the tenant's public JWKS endpoint."""

    def __init__(self, tenant_id: str, server_app_id: str) -> None:
        self._tenant_id = tenant_id
        self._server_app_id = server_app_id
        # PyJWKClient fetches and caches Entra ID's public signing keys.
        # Automatically refreshes when a new key ID (kid) is encountered.
        self._jwks_client = jwt.PyJWKClient(
            f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys",
            cache_keys=True,
        )

    def get_user_context(self, token: str) -> UserContext:
        """
        Validates the token and returns a UserContext containing:
          - user_id: the oid claim (stable, immutable user identifier)
          - groups:  Azure AD group IDs the user belongs to (from groups claim)

        The groups claim is present in the token only when the app registration
        has groupMembershipClaims configured. If the user is in >200 groups,
        Entra ID omits the claim (overage) — groups will be empty in that case.
        """
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=f"api://{self._server_app_id}",
                options={"verify_exp": True},
            )
            user_id = payload.get("oid", "")
            if not user_id:
                raise AuthenticationError("Token missing 'oid' claim")

            # Extract group memberships for document-level ACL.
            # Empty list means no group restrictions apply for this user.
            groups: list[str] = payload.get("groups", [])

            return UserContext(user_id=user_id, groups=groups)

        except jwt.ExpiredSignatureError:
            raise AuthenticationError("Token has expired")
        except jwt.InvalidAudienceError:
            raise AuthenticationError("Token audience does not match server app ID")
        except jwt.PyJWTError as exc:
            raise AuthenticationError(f"Token validation failed: {exc}")


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
) -> UserContext:
    """
    FastAPI dependency — returns a UserContext for the current request.

    USE_AUTHENTICATION=false:
        Returns anonymous UserContext (user_id="", groups=[]).
        All documents are shared.

    USE_AUTHENTICATION=true + valid token:
        Returns UserContext with oid and groups from the JWT.

    USE_AUTHENTICATION=true + no/invalid token:
        ENABLE_UNAUTHENTICATED_ACCESS=true  → returns anonymous UserContext.
        ENABLE_UNAUTHENTICATED_ACCESS=false → raises 401.
    """
    settings = request.app.state.settings

    if not settings.use_authentication:
        return UserContext()

    if credentials is None:
        if settings.enable_unauthenticated_access:
            return UserContext()
        raise HTTPException(status_code=401, detail="Authorization header required")

    auth_helper: AuthHelper = request.app.state.auth_helper
    try:
        return auth_helper.get_user_context(credentials.credentials)
    except AuthenticationError as exc:
        if settings.enable_unauthenticated_access:
            logger.warning("Token validation failed, falling back to anonymous: %s", exc)
            return UserContext()
        raise HTTPException(status_code=401, detail=str(exc))
