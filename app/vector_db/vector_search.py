class VectorSearch:
    """Executes permission-filtered ChromaDB similarity searches."""

    def __init__(self, collection):
        self.collection = collection

    def search(
        self,
        query_embedding: list[float],
        authorized_chunk_ids: list[str],
        top_k: int = 5
    ) -> list[dict]:
        """
        Search only chunks explicitly authorized by
        the backend authorization service.
        """

        if not query_embedding:
            raise ValueError("Query embedding cannot be empty")

        if top_k <= 0:
            raise ValueError("top_k must be positive")

        # Default deny: never perform unrestricted retrieval.
        if not authorized_chunk_ids:
            return []

        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=top_k,
            where={
                "chunk_id": {
                    "$in": authorized_chunk_ids
                }
            },
            include=[
                "documents",
                "metadatas",
                "distances"
            ]
        )

        matches = []

        ids = results["ids"][0]
        documents = results["documents"][0]
        metadatas = results["metadatas"][0]
        distances = results["distances"][0]

        authorized_set = set(authorized_chunk_ids)

        for chunk_id, document, metadata, distance in zip(
            ids,
            documents,
            metadatas,
            distances
        ):

            if chunk_id not in authorized_set:
                continue

            matches.append({
                "chunk_id": chunk_id,
                "text": document,
                "metadata": metadata,
                "distance": distance
            })

        return matches