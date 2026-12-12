from app.indexing.duplicate_detector import DuplicateDetector
from app.indexing.incremental_indexer import IncrementalIndexer


class DocumentIndexer:
    """
    Coordinates document indexing decisions.

    Responsibilities:
    1. Detect duplicate PDFs.
    2. Prepare new document indexing decisions.
    3. Compare document versions.
    4. Identify pages requiring processing.
    5. Identify chunks requiring new embeddings.

    Does not directly write to PostgreSQL or ChromaDB.
    """

    def __init__(self):
        self.duplicate_detector = DuplicateDetector()
        self.incremental_indexer = IncrementalIndexer()

    def prepare_new_document(
        self,
        pdf_bytes: bytes,
        existing_documents: list[dict]
    ) -> dict:
        """
        Determine whether an uploaded PDF already exists.
        """

        file_hash = self.duplicate_detector.calculate_hash(
            pdf_bytes
        )

        duplicate = self.duplicate_detector.find_duplicate(
            pdf_bytes,
            existing_documents
        )

        if duplicate is not None:
            return {
                "is_duplicate": True,
                "existing_document": duplicate,
                "file_hash": file_hash,
                "requires_indexing": False
            }

        return {
            "is_duplicate": False,
            "existing_document": None,
            "file_hash": file_hash,
            "requires_indexing": True
        }

    def prepare_document_update(
        self,
        old_pages: list[dict],
        new_pages: list[dict],
        old_chunks: list[dict],
        new_chunks: list[dict]
    ) -> dict:
        """
        Prepare an incremental indexing plan
        for an updated PDF document.
        """

        page_plan = self.incremental_indexer.plan_pages(
            old_pages=old_pages,
            new_pages=new_pages
        )

        chunk_plan = self.incremental_indexer.plan_chunks(
            old_chunks=old_chunks,
            new_chunks=new_chunks
        )

        return {
            "page_plan": page_plan,
            "chunk_plan": chunk_plan,
            "pages_to_process": len(
                page_plan["process_pages"]
            ),
            "pages_to_reuse": len(
                page_plan["reuse_pages"]
            ),
            "chunks_to_embed": len(
                chunk_plan["generate_embeddings"]
            ),
            "embeddings_to_reuse": len(
                chunk_plan["reuse_embeddings"]
            )
        }