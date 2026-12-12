from uuid import UUID


class DocumentDeletion:
    """Coordinates secure deletion of a logical PDF document."""

    def __init__(
        self,
        authorize_action,
        mark_document_deleted,
        vector_deletion,
        record_audit
    ):
        self.authorize_action = authorize_action
        self.mark_document_deleted = mark_document_deleted
        self.vector_deletion = vector_deletion
        self.record_audit = record_audit

    def delete(
        self,
        user_id: UUID,
        document_id: UUID
    ) -> dict:

        # Step 1: Verify permission.
        if not self.authorize_action(
            user_id,
            "delete",
            "document",
            document_id
        ):
            raise PermissionError(
                "User is not authorized to delete this document"
            )

        # Step 2: Mark all versions and searchable
        # content unavailable in PostgreSQL.
        self.mark_document_deleted(document_id)

        # Step 3: Remove associated vectors.
        self.vector_deletion.delete_document(document_id)

        # Step 4: Record the completed operation.
        self.record_audit(
            user_id=user_id,
            action="document_delete",
            resource_id=document_id
        )

        return {
            "document_id": str(document_id),
            "status": "deleted"
        }