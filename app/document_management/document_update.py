from uuid import UUID

from app.indexing.document_indexer import DocumentIndexer


class DocumentUpdate:
    """Prepares an incremental update for an existing document."""

    def __init__(
        self,
        authorize_action,
        document_indexer: DocumentIndexer,
        record_audit
    ):
        self.authorize_action = authorize_action
        self.document_indexer = document_indexer
        self.record_audit = record_audit

    def prepare_update(
        self,
        user_id: UUID,
        document_id: UUID,
        old_pages: list[dict],
        new_pages: list[dict],
        old_chunks: list[dict],
        new_chunks: list[dict]
    ) -> dict:

        # Step 1: Verify permission.
        if not self.authorize_action(
            user_id,
            "update",
            "document",
            document_id
        ):
            raise PermissionError(
                "User is not authorized to update this document"
            )

        # Step 2: Prepare the incremental indexing plan.
        indexing_plan = (
            self.document_indexer.prepare_document_update(
                old_pages=old_pages,
                new_pages=new_pages,
                old_chunks=old_chunks,
                new_chunks=new_chunks
            )
        )

        # Step 3: Record that an update was prepared.
        self.record_audit(
            user_id=user_id,
            action="document_update_prepared",
            resource_id=document_id
        )

        return {
            "document_id": str(document_id),
            "status": "update_prepared",
            "indexing_plan": indexing_plan
        }