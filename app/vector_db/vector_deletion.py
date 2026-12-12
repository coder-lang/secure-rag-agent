from uuid import UUID


class VectorDeletion:
    """Deletes vectors from a ChromaDB collection."""

    def __init__(self, collection):
        self.collection = collection

    def delete_chunk(
        self,
        chunk_id: UUID
    ) -> None:
        """Delete one specific chunk embedding."""

        self.collection.delete(
            ids=[str(chunk_id)]
        )

    def delete_page(
        self,
        page_id: UUID
    ) -> None:
        """Delete all vectors associated with one page."""

        self.collection.delete(
            where={
                "page_id": str(page_id)
            }
        )

    def delete_document(
        self,
        document_id: UUID
    ) -> None:
        """Delete all vectors associated with a document."""

        self.collection.delete(
            where={
                "document_id": str(document_id)
            }
        )

    def delete_version(
        self,
        version_id: UUID
    ) -> None:
        """Delete vectors associated with one document version."""

        self.collection.delete(
            where={
                "version_id": str(version_id)
            }
        )