from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.chunk import Chunk


class ChunkRepository:
    """Handles PostgreSQL persistence for text chunks."""

    def __init__(self, db: Session):
        self.db = db

    def create(self, chunk: Chunk) -> Chunk:
        self.db.execute(
            text("""
                INSERT INTO chunks (
                    chunk_id,
                    document_id,
                    version_id,
                    page_id,
                    payload
                )
                VALUES (
                    :chunk_id,
                    :document_id,
                    :version_id,
                    :page_id,
                    CAST(:payload AS JSONB)
                )
            """),
            {
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "version_id": chunk.version_id,
                "page_id": chunk.page_id,
                "payload": chunk.model_dump_json(),
            },
        )

        self.db.commit()

        return chunk

    def get(self, chunk_id: UUID) -> Chunk | None:
        result = self.db.execute(
            text("""
                SELECT payload
                FROM chunks
                WHERE chunk_id = :chunk_id
            """),
            {
                "chunk_id": chunk_id
            },
        ).scalar_one_or_none()

        if result is None:
            return None

        return Chunk.model_validate(result)

    def list_by_page(
        self,
        page_id: UUID,
    ) -> list[Chunk]:

        results = self.db.execute(
            text("""
                SELECT payload
                FROM chunks
                WHERE page_id = :page_id
                ORDER BY (payload->>'chunk_index')::integer
            """),
            {
                "page_id": page_id
            },
        ).scalars()

        return [
            Chunk.model_validate(record)
            for record in results
        ]