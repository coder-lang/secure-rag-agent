from uuid import UUID

from app.rag.query_embedding import QueryEmbedding
from app.vector_db.vector_search import VectorSearch


class Retriever:
    """Retrieves authorized document chunks."""

    def __init__(
        self,
        query_embedding: QueryEmbedding,
        vector_search: VectorSearch
    ):
        self.query_embedding = query_embedding
        self.vector_search = vector_search

    def retrieve(
        self,
        question: str,
        authorized_chunk_ids: list[str],
        top_k: int = 5
    ) -> list[dict]:
        if not authorized_chunk_ids:
            return []

        query_vector = self.query_embedding.generate(
            question
        )

        results = self.vector_search.search(
            query_embedding=query_vector,
            authorized_chunk_ids=authorized_chunk_ids,
            top_k=top_k
        )

        return results