from uuid import UUID


class VectorWriter:
    """Writes document chunks and embeddings to ChromaDB."""

    def __init__(self, collection):
        self.collection = collection

    def upsert_chunk(
        self,
        chunk_id: UUID,
        document_id: UUID,
        version_id: UUID,
        page_id: UUID,
        page_number: int,
        chunk_index: int,
        text: str,
        embedding: list[float],
        embedding_schema_id: str,
        classification: str = "restricted"
    ) -> None:
        """Insert or update one chunk embedding."""

        if not text.strip():
            raise ValueError("Chunk text cannot be empty")

        if not embedding:
            raise ValueError("Embedding cannot be empty")

        metadata = {
            "chunk_id": str(chunk_id),
            "document_id": str(document_id),
            "version_id": str(version_id),
            "page_id": str(page_id),
            "page_number": page_number,
            "chunk_index": chunk_index,
            "embedding_schema_id": embedding_schema_id,
            "classification": classification,
            "status": "staging"
        }

        self.collection.upsert(
            ids=[str(chunk_id)],
            documents=[text],
            embeddings=[embedding],
            metadatas=[metadata]
        )

    def upsert_chunks(
        self,
        chunks: list[dict]
    ) -> None:
        """Insert or update a batch of chunk embeddings."""

        if not chunks:
            return

        ids = []
        documents = []
        embeddings = []
        metadatas = []

        for chunk in chunks:

            chunk_id = str(chunk["chunk_id"])

            ids.append(chunk_id)
            documents.append(chunk["text"])
            embeddings.append(chunk["embedding"])

            metadatas.append({
                "chunk_id": chunk_id,
                "document_id": str(chunk["document_id"]),
                "version_id": str(chunk["version_id"]),
                "page_id": str(chunk["page_id"]),
                "page_number": chunk["page_number"],
                "chunk_index": chunk["chunk_index"],
                "embedding_schema_id": chunk["embedding_schema_id"],
                "classification": chunk.get(
                    "classification",
                    "restricted"
                ),
                "status": chunk.get("status", "staging")
            })

        self.collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas
        )