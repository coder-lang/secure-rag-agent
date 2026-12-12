from uuid import UUID

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWTError


class TokenValidator:
    """Validates Microsoft Entra ID v2 access tokens."""

    def __init__(
        self,
        tenant_id: str,
        audience: str,
    ):
        self.tenant_id = str(UUID(tenant_id))
        self.audience = audience

        self.issuer = (
            f"https://login.microsoftonline.com/"
            f"{self.tenant_id}/v2.0"
        )

        self.jwks_url = (
            f"https://login.microsoftonline.com/"
            f"{self.tenant_id}/discovery/v2.0/keys"
        )

        self.jwks_client = PyJWKClient(
            self.jwks_url,
            cache_jwk_set=True,
            lifespan=300,
        )

    def validate(self, token: str) -> dict:
        """Return verified token claims or raise ValueError."""

        if not token:
            raise ValueError("Access token is missing")

        try:
            signing_key = (
                self.jwks_client.get_signing_key_from_jwt(
                    token
                )
            )

            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                options={
                    "require": [
                        "exp",
                        "iat",
                        "iss",
                        "aud",
                        "tid",
                        "oid",
                        "ver",
                    ]
                },
                leeway=60,
            )

            if claims["tid"] != self.tenant_id:
                raise ValueError("Invalid tenant")

            if claims["ver"] != "2.0":
                raise ValueError("Unsupported token version")

            UUID(claims["oid"])

            return claims

        except (PyJWTError, ValueError) as exc:
            raise ValueError(
                "Invalid or expired access token"
            ) from exc