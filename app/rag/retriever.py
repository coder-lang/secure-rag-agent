from uuid import UUID

from app.observability.retrieval_tracer import RetrievalTracer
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
        self.tracer = RetrievalTracer()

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

        collection = getattr(self.vector_search.collection, "name", "unknown")
        with self.tracer.trace_search(collection, top_k) as span:
            results = self.vector_search.search(
                query_embedding=query_vector,
                authorized_chunk_ids=authorized_chunk_ids,
                top_k=top_k
            )
            self.tracer.record_results(
                span, len(results), len(authorized_chunk_ids)
            )

        return results
