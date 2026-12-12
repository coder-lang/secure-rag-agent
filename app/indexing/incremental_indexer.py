from app.indexing.page_comparator import PageComparator
from app.indexing.chunk_comparator import ChunkComparator


class IncrementalIndexer:
    """Builds an incremental indexing plan."""

    def __init__(self):

        self.page_comparator = PageComparator()
        self.chunk_comparator = ChunkComparator()

    def plan_pages(
        self,
        old_pages: list[dict],
        new_pages: list[dict]
    ) -> dict:
        """Identify pages requiring processing."""

        comparison = self.page_comparator.compare(
            old_pages,
            new_pages
        )

        return {
            "reuse_pages": comparison["unchanged"],
            "process_pages": comparison["added_or_changed"],
            "obsolete_pages": comparison["removed_or_changed"]
        }

    def plan_chunks(
        self,
        old_chunks: list[dict],
        new_chunks: list[dict]
    ) -> dict:
        """Identify chunks requiring embedding changes."""

        comparison = self.chunk_comparator.compare(
            old_chunks,
            new_chunks
        )

        return {
            "reuse_embeddings": comparison["unchanged"],
            "generate_embeddings": comparison["added"],
            "obsolete_chunks": comparison["removed"]
        }