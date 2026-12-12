from uuid import UUID

from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)

from app.authorization.document_access import DocumentAccess


class PageAccess:
    """Evaluates document and page-level read access."""

    def __init__(self):
        self.document_access = DocumentAccess()

    def can_read(
        self,
        user_id: UUID,
        role_ids: list[UUID],
        document_id: UUID,
        page_id: UUID,
        permissions: list[Permission],
        department: str | None = None,
        classification: str | None = None,
    ) -> bool:

        # First evaluate parent document access.
        document_allowed = self.document_access.can_read(
            user_id=user_id,
            role_ids=role_ids,
            document_id=document_id,
            permissions=permissions,
            department=department,
            classification=classification,
        )

        if not document_allowed:
            return False

        # Page-specific restrictions can narrow document access.
        relevant = []

        for permission in permissions:

            if permission.action != PermissionAction.READ:
                continue

            if permission.resource_type != ResourceType.PAGE:
                continue

            if permission.resource_id != str(page_id):
                continue

            if permission.principal_type == PrincipalType.USER:
                applies = permission.principal_id == str(user_id)
            else:
                applies = permission.principal_id in {
                    str(role_id) for role_id in role_ids
                }

            if not applies:
                continue

            relevant.append(permission)

        # An applicable page-level deny overrides inherited access.
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)

        for permission in relevant:

            if (
                permission.expires_at is not None
                and permission.expires_at <= now
            ):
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