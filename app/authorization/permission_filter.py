from uuid import UUID

from app.authorization.chunk_access import ChunkAccess
from app.authorization.information_access import InformationAccess

from app.models.permission import Permission


class PermissionFilter:
    """Builds a fail-closed authorized chunk scope."""

    def __init__(self):
        self.chunk_access = ChunkAccess()
        self.information_access = InformationAccess()

    def authorized_chunk_ids(
        self,
        user_id: UUID,
        role_ids: list[UUID],
        chunks: list[dict],
        permissions: list[Permission],
        department: str | None = None,
    ) -> list:
        authorized = []

        for chunk in chunks:

            # Deleted or unpublished content must never be retrieved.
            if chunk.get("status") != "active":
                continue

            # Every chunk must have valid resource references.
            try:
                document_id = UUID(str(chunk["document_id"]))
                page_id = UUID(str(chunk["page_id"]))
                chunk_id = UUID(str(chunk["chunk_id"]))
                classification = chunk["classification"]
                information_ids = chunk["information_ids"]
            except (KeyError, TypeError, ValueError):
                continue

            if not isinstance(information_ids, list):
                continue

            if not isinstance(classification, str):
                continue

            allowed = self.chunk_access.can_read(
                user_id=user_id,
                role_ids=role_ids,
                document_id=document_id,
                page_id=page_id,
                chunk_id=chunk_id,
                permissions=permissions,
                department=department,
                classification=classification,
            )

            if not allowed:
                continue

            # Every separately restricted information unit
            # inside the chunk must also be authorized.
            information_allowed = all(
                self.information_access.can_read(
                    user_id=user_id,
                    role_ids=role_ids,
                    information_id=information_id,
                    permissions=permissions,
                    department=department,
                    classification=classification,
                )
                for information_id in information_ids
            )

            if information_allowed:
                authorized.append(str(chunk_id))

        return authorized