from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.document import Document


class DocumentRepository:
    """Handles PostgreSQL persistence for documents."""

    def __init__(self, db: Session):
        self.db = db

    def create(self, document: Document) -> Document:
        self.db.execute(
            text("""
                INSERT INTO documents (
                    document_id,
                    payload
                )
                VALUES (
                    :document_id,
                    CAST(:payload AS JSONB)
                )
            """),
            {
                "document_id": document.document_id,
                "payload": document.model_dump_json(),
            },
        )

        self.db.commit()
        return document

    def get(self, document_id: UUID) -> Document | None:
        result = self.db.execute(
            text("""
                SELECT payload
                FROM documents
                WHERE document_id = :document_id
            """),
            {
                "document_id": document_id
            },
        ).scalar_one_or_none()

        if result is None:
            return None

        return Document.model_validate(result)

    def update(self, document: Document) -> bool:
        result = self.db.execute(
            text("""
                UPDATE documents
                SET payload = CAST(:payload AS JSONB)
                WHERE document_id = :document_id
            """),
            {
                "document_id": document.document_id,
                "payload": document.model_dump_json(),
            },
        )

        self.db.commit()

        return result.rowcount > 0