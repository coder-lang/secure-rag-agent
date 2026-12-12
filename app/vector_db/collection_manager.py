from chromadb.api.models.Collection import Collection


class CollectionManager:
    """Manages ChromaDB vector collections."""

    def __init__(self, client):
        self.client = client

    def create_collection(
        self,
        collection_name: str,
        similarity_metric: str = "cosine"
    ) -> Collection:
        """Create a collection if it does not exist."""

        if similarity_metric not in {"cosine", "l2", "ip"}:
            raise ValueError("Unsupported similarity metric")

        return self.client.get_or_create_collection(
            name=collection_name,
            metadata={
                "hnsw:space": similarity_metric
            },
            embedding_function=None
        )

    def get_collection(
        self,
        collection_name: str
    ) -> Collection:
        """Retrieve an existing collection."""

        return self.client.get_collection(
            name=collection_name,
            embedding_function=None
        )

    def list_collections(self):
        """List available collections."""
        return self.client.list_collections()

    def delete_collection(
        self,
        collection_name: str
    ) -> None:
        """Delete an entire collection."""
        self.client.delete_collection(
            name=collection_name
        )