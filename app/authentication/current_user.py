from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from app.authentication.entra_auth import (
    EntraAuth,
    get_entra_auth,
)


bearer_scheme = HTTPBearer(
    auto_error=False
)


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified identity of the caller."""

    entra_object_id: UUID
    entra_tenant_id: UUID
    username: str | None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
    auth: EntraAuth = Depends(get_entra_auth),
) -> AuthenticatedUser:
    """Authenticate a delegated user calling the RAG API."""

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = auth.authenticate(
            credentials.credentials
        )

        # This API currently accepts delegated user tokens only.
        scopes = claims.get("scp", "").split()

        import os

        required_scope = os.environ.get(
            "ENTRA_REQUIRED_SCOPE"
        )

        if not required_scope:
            raise RuntimeError(
                "ENTRA_REQUIRED_SCOPE is not configured"
            )

        if required_scope not in scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Required API scope is missing",
            )

        return AuthenticatedUser(
            entra_object_id=UUID(claims["oid"]),
            entra_tenant_id=UUID(claims["tid"]),
            username=claims.get(
                "preferred_username"
            ),
        )

    except HTTPException:
        raise

    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        )