from uuid import UUID


class ChunkDeletion:
    """Coordinates secure deletion of an individual chunk."""

    def __init__(
        self,
        authorize_action,
        mark_chunk_deleted,
        vector_deletion,
        record_audit
    ):
        self.authorize_action = authorize_action
        self.mark_chunk_deleted = mark_chunk_deleted
        self.vector_deletion = vector_deletion
        self.record_audit = record_audit

    def delete(
        self,
        user_id: UUID,
        chunk_id: UUID
    ) -> dict:

        # Step 1: Verify deletion permission.
        if not self.authorize_action(
            user_id,
            "delete",
            "chunk",
            chunk_id
        ):
            raise PermissionError(
                "User is not authorized to delete this chunk"
            )

        # Step 2: Mark the chunk unavailable in PostgreSQL.
        # This operation must commit before returning.
        self.mark_chunk_deleted(chunk_id)

        # Step 3: Remove its embedding from ChromaDB.
        self.vector_deletion.delete_chunk(chunk_id)

        # Step 4: Record the completed operation.
        self.record_audit(
            user_id=user_id,
            action="chunk_delete",
            resource_id=chunk_id
        )

        return {
            "chunk_id": str(chunk_id),
            "status": "deleted"
        }