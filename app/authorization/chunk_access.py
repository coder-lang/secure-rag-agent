from datetime import datetime, timezone
from uuid import UUID

from app.authorization.page_access import PageAccess

from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)


class ChunkAccess:
    """Evaluates document, page and chunk permissions."""

    def __init__(self):
        self.page_access = PageAccess()

    def can_read(
        self,
        user_id: UUID,
        role_ids: list[UUID],
        document_id: UUID,
        page_id: UUID,
        chunk_id: UUID,
        permissions: list[Permission],
        department: str | None = None,
        classification: str | None = None,
    ) -> bool:

        parent_allowed = self.page_access.can_read(
            user_id=user_id,
            role_ids=role_ids,
            document_id=document_id,
            page_id=page_id,
            permissions=permissions,
            department=department,
            classification=classification,
        )

        if not parent_allowed:
            return False

        now = datetime.now(timezone.utc)

        for permission in permissions:

            if permission.action != PermissionAction.READ:
                continue

            if permission.resource_type != ResourceType.CHUNK:
                continue

            if permission.resource_id != str(chunk_id):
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

            if permission.effect == PermissionEffect.DENY:
                return False

        return True