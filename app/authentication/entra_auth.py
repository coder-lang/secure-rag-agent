import os
from functools import lru_cache

from app.authentication.token_validator import TokenValidator


class EntraAuth:
    """Configures Microsoft Entra authentication."""

    def __init__(self):
        tenant_id = os.environ.get("ENTRA_TENANT_ID")
        audience = os.environ.get("ENTRA_API_AUDIENCE")

        if not tenant_id:
            raise ValueError(
                "ENTRA_TENANT_ID is required"
            )

        if not audience:
            raise ValueError(
                "ENTRA_API_AUDIENCE is required"
            )

        self.validator = TokenValidator(
            tenant_id=tenant_id,
            audience=audience,
        )

    def authenticate(self, access_token: str) -> dict:
        """Validate an access token and return verified claims."""

        return self.validator.validate(access_token)


@lru_cache(maxsize=1)
def get_entra_auth() -> EntraAuth:
    """Reuse the authentication provider."""

    return EntraAuth()