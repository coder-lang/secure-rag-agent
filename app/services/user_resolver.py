from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.user import User


class UserResolver:
    """
    Resolves an authenticated Entra identity
    to an internal application user.
    """

    def __init__(
        self,
        session_factory,
        tenant_id: UUID,
    ):
        self.session_factory = session_factory
        self.tenant_id = tenant_id

    def resolve(
        self,
        entra_object_id: UUID,
    ) -> User | None:
        """
        Resolve a verified Entra object ID.

        Only users belonging to the configured
        tenant can be returned.
        """

        with self.session_factory() as db:

            result = db.execute(
                text("""
                    SELECT payload
                    FROM users
                    WHERE entra_object_id = :object_id
                      AND entra_tenant_id = :tenant_id
                """),
                {
                    "object_id": entra_object_id,
                    "tenant_id": self.tenant_id,
                },
            ).scalar_one_or_none()

            if result is None:
                return None

            user = User.model_validate(result)

            if not user.is_active:
                return None

            return user