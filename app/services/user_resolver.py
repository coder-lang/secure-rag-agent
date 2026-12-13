from uuid import UUID

from sqlalchemy import text
from app.models.user import User


class UserResolver:
    """Maps verified provider identities to canonical application users."""

    def __init__(
        self,
        session_factory,
        tenant_id: UUID,
    ):
        self.session_factory = session_factory
        self.tenant_id = tenant_id

    def resolve_entra(self, entra_object_id: UUID, tenant_id: UUID) -> User | None:
        subject = f"{tenant_id}:{entra_object_id}"

        with self.session_factory() as db:

            result = db.execute(
                text("""
                    SELECT u.payload
                    FROM auth_identities i
                    JOIN users u ON u.user_id = i.user_id
                    WHERE i.provider='entra' AND i.subject=:subject
                """), {"subject": subject},
            ).scalar_one_or_none()

            # Backward compatibility for users provisioned before identity mapping.
            if result is None:
                result = db.execute(
                    text("""
                        SELECT payload
                        FROM users
                        WHERE entra_object_id = :object_id
                          AND entra_tenant_id = :tenant_id
                    """),
                    {"object_id": entra_object_id, "tenant_id": tenant_id},
                ).scalar_one_or_none()

            if result is None:
                return None

            user = User.model_validate(result)

            if not user.is_active:
                return None

            return user

    def resolve_internal(self, user_id: UUID) -> User | None:
        with self.session_factory() as db:
            result = db.execute(
                text("SELECT payload FROM users WHERE user_id=:id"),
                {"id": user_id},
            ).scalar_one_or_none()
            if result is None:
                return None
            user = User.model_validate(result)
            return user if user.is_active else None

    # Kept for compatibility with existing internal integrations.
    def resolve(self, entra_object_id: UUID) -> User | None:
        return self.resolve_entra(entra_object_id, self.tenant_id)
