from uuid import UUID

from app.models.role import Role
from app.models.user import User


class RoleChecker:
    """Resolves active roles assigned to a user."""

    def get_active_roles(
        self,
        user: User,
        available_roles: list[Role]
    ) -> list[Role]:

        if not user.is_active:
            return []

        assigned_ids = set(user.role_ids)

        return [
            role
            for role in available_roles
            if role.role_id in assigned_ids
            and role.is_active
        ]

    def has_role(
        self,
        user: User,
        role_id: UUID,
        available_roles: list[Role]
    ) -> bool:

        active_roles = self.get_active_roles(
            user,
            available_roles
        )

        return any(
            role.role_id == role_id
            for role in active_roles
        )