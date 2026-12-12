from uuid import UUID


class PageDeletion:
    """Coordinates secure deletion of a PDF page from the index."""

    def __init__(
        self,
        authorize_action,
        mark_page_deleted,
        vector_deletion,
        record_audit
    ):
        self.authorize_action = authorize_action
        self.mark_page_deleted = mark_page_deleted
        self.vector_deletion = vector_deletion
        self.record_audit = record_audit

    def delete(
        self,
        user_id: UUID,
        page_id: UUID
    ) -> dict:

        # Step 1: Check authorization.
        if not self.authorize_action(
            user_id,
            "delete",
            "page",
            page_id
        ):
            raise PermissionError(
                "User is not authorized to delete this page"
            )

        # Step 2: Mark the page and its searchable
        # content unavailable in PostgreSQL.
        self.mark_page_deleted(page_id)

        # Step 3: Delete page-specific vectors.
        self.vector_deletion.delete_page(page_id)

        # Step 4: Record the deletion.
        self.record_audit(
            user_id=user_id,
            action="page_delete",
            resource_id=page_id
        )

        return {
            "page_id": str(page_id),
            "status": "deleted"
        }