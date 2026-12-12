from datetime import datetime, timezone
from uuid import UUID

from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)


class InformationAccess:
    """Evaluates explicit information-level restrictions."""

    def can_read(
        self,
        user_id: UUID,
        role_ids: list[UUID],
        information_id: str,
        permissions: list[Permission],
        department: str | None = None,
        classification: str | None = None,
    ) -> bool:

        now = datetime.now(timezone.utc)

        applicable = []

        for permission in permissions:

            if permission.action != PermissionAction.READ:
                continue

            if permission.resource_type != ResourceType.INFORMATION:
                continue

            if permission.resource_id != information_id:
                continue

            if (
                permission.expires_at is not None
                and permission.expires_at <= now
            ):
                continue

            if permission.principal_type == PrincipalType.USER:
                applies = permission.principal_id == str(user_id)
            else:
                applies = permission.principal_id in {
                    str(role_id) for role_id in role_ids
                }

            if not applies:
                continue

            if (
                permission.department is not None
                and permission.department != department
            ):
                continue

            if (
                permission.classification is not None
                and permission.classification != classification
            ):
                continue

            applicable.append(permission)

        if any(
            rule.effect == PermissionEffect.DENY
            for rule in applicable
        ):
            return False

        return any(
            rule.effect == PermissionEffect.ALLOW
            for rule in applicable
        )