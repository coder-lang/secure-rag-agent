import os

from app.vector_db.chroma_client import ChromaClient
from app.vector_db.collection_manager import CollectionManager


class CollectionInitializer:
    """Initializes the ChromaDB collection."""

    def __init__(self):

        chroma = ChromaClient()

        self.client = chroma.get_client()

        self.collection_manager = CollectionManager(
            client=self.client
        )

    def initialize(self) -> None:

        collection_name = os.getenv(
            "CHROMA_COLLECTION",
            "rag_documents_v1"
        )

        similarity_metric = os.getenv(
            "CHROMA_SIMILARITY_METRIC",
            "cosine"
        )

        collection = (
            self.collection_manager.create_collection(
                collection_name=collection_name,
                similarity_metric=similarity_metric
            )
        )

        print(
            f"ChromaDB collection ready: {collection.name}"
        )

        print(
            f"Existing vector records: {collection.count()}"
        )


def main():
    initializer = CollectionInitializer()
    initializer.initialize()


if __name__ == "__main__":
    main()