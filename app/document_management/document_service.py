from uuid import UUID


class DocumentService:
    """Provides document management operations."""

    def __init__(
        self,
        document_repository,
        document_deletion,
        page_deletion,
        chunk_deletion,
        document_update
    ):
        self.document_repository = document_repository
        self.document_deletion = document_deletion
        self.page_deletion = page_deletion
        self.chunk_deletion = chunk_deletion
        self.document_update = document_update

    def get_document(
        self,
        document_id: UUID
    ):
        """
        Internal metadata lookup.

        Caller must enforce authorization before
        exposing the result to a user.
        """
        return self.document_repository.get(document_id)

    def delete_document(
        self,
        user_id: UUID,
        document_id: UUID
    ):
        return self.document_deletion.delete(
            user_id=user_id,
            document_id=document_id
        )

    def delete_page(
        self,
        user_id: UUID,
        page_id: UUID
    ):
        return self.page_deletion.delete(
            user_id=user_id,
            page_id=page_id
        )

    def delete_chunk(
        self,
        user_id: UUID,
        chunk_id: UUID
    ):
        return self.chunk_deletion.delete(
            user_id=user_id,
            chunk_id=chunk_id
        )

    def prepare_document_update(
        self,
        user_id: UUID,
        document_id: UUID,
        old_pages: list[dict],
        new_pages: list[dict],
        old_chunks: list[dict],
        new_chunks: list[dict]
    ):
        return self.document_update.prepare_update(
            user_id=user_id,
            document_id=document_id,
            old_pages=old_pages,
            new_pages=new_pages,
            old_chunks=old_chunks,
            new_chunks=new_chunks
        )