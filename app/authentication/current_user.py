from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)

from app.config import settings
from app.authentication.custom_auth import get_custom_auth
from app.authentication.entra_auth import EntraAuth, get_entra_auth
from app.metadata_db.postgres_connection import SessionLocal
from app.services.user_resolver import UserResolver


bearer_scheme = HTTPBearer(
    auto_error=False
)


@dataclass(frozen=True)
class AuthenticatedUser:
    """Canonical internal identity shared by all authentication providers."""

    user_id: UUID
    provider: str
    username: str | None
    email: str | None
    token_jti: UUID
    token_expires_at: datetime


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
) -> AuthenticatedUser:
    """Use exactly the configured provider; provider errors never trigger fallback."""

    audit = get_custom_auth()
    if credentials is None:
        audit.record_auth_event("authentication", outcome="denied",
                                provider=settings.AUTH_PROVIDER)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        if settings.AUTH_PROVIDER == "custom":
            auth = audit
            user, jti = auth.authenticate_access_token(credentials.credentials)
            # Decode again only after signature/issuer/audience validation to obtain exp.
            claims = jwt.decode(
                credentials.credentials, settings.JWT_SECRET_KEY,
                algorithms=[settings.JWT_ALGORITHM], issuer=auth.ISSUER,
                audience=auth.AUDIENCE,
            )
            auth.record_auth_event("authentication", user_id=user.user_id,
                                   outcome="success", provider="custom")
            return AuthenticatedUser(
                user_id=user.user_id, provider="custom", username=user.username,
                email=user.email, token_jti=jti,
                token_expires_at=datetime.fromtimestamp(claims["exp"], timezone.utc),
            )

        if settings.AUTH_PROVIDER != "entra":
            audit.record_auth_event("authentication", outcome="denied",
                                    provider=settings.AUTH_PROVIDER)
            raise HTTPException(status_code=503, detail="Authentication provider is unavailable")
        auth: EntraAuth = get_entra_auth()
        claims = auth.authenticate(credentials.credentials)
        if settings.ENTRA_REQUIRED_SCOPE not in claims.get("scp", "").split():
            audit.record_auth_event("authentication", outcome="denied", provider="entra")
            raise HTTPException(status_code=403, detail="Required API scope is missing")
        object_id, tenant_id = UUID(claims["oid"]), UUID(claims["tid"])
        user = UserResolver(SessionLocal, tenant_id).resolve_entra(object_id, tenant_id)
        if user is None:
            audit.record_auth_event("authentication", outcome="denied", provider="entra")
            raise HTTPException(status_code=403, detail="User account is not authorized")
        # Entra tokens do not have an API-side revocation id; Entra expiry is authoritative.
        token_exp = datetime.fromtimestamp(float(claims["exp"]), timezone.utc)
        audit.record_auth_event("authentication", user_id=user.user_id,
                                outcome="success", provider="entra")
        return AuthenticatedUser(
            user_id=user.user_id, provider="entra", username=user.username,
            email=user.email, token_jti=UUID(int=0), token_expires_at=token_exp,
        )
    except HTTPException:
        raise
    except (ValueError, KeyError, TypeError):
        audit.record_auth_event("authentication", outcome="denied",
                                provider=settings.AUTH_PROVIDER)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        )
