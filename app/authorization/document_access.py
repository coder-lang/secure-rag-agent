from datetime import datetime, timezone
from uuid import UUID

from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)


class DocumentAccess:
    """Evaluates document-level read permissions."""

    def can_read(
        self,
        user_id: UUID,
        role_ids: list[UUID],
        document_id: UUID,
        permissions: list[Permission],
        department: str | None = None,
        classification: str | None = None,
    ) -> bool:

        now = datetime.now(timezone.utc)

        matching = []

        for permission in permissions:

            if permission.action != PermissionAction.READ:
                continue

            if permission.resource_type != ResourceType.DOCUMENT:
                continue

            if permission.resource_id != str(document_id):
                continue

            if (
                permission.expires_at is not None
                and permission.expires_at <= now
            ):
                continue

            if permission.principal_type == PrincipalType.USER:
                principal_matches = (
                    permission.principal_id == str(user_id)
                )
            else:
                principal_matches = (
                    permission.principal_id
                    in {str(role_id) for role_id in role_ids}
                )

            if not principal_matches:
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

            matching.append(permission)

        if any(
            rule.effect == PermissionEffect.DENY
            for rule in matching
        ):
            return False

        return any(
            rule.effect == PermissionEffect.ALLOW
            for rule in matching
        )