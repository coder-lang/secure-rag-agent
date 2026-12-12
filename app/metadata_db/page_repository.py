from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.page import Page


class PageRepository:
    """Handles PostgreSQL persistence for PDF pages."""

    def __init__(self, db: Session):
        self.db = db

    def create(self, page: Page) -> Page:
        self.db.execute(
            text("""
                INSERT INTO pages (
                    page_id,
                    document_id,
                    version_id,
                    payload
                )
                VALUES (
                    :page_id,
                    :document_id,
                    :version_id,
                    CAST(:payload AS JSONB)
                )
            """),
            {
                "page_id": page.page_id,
                "document_id": page.document_id,
                "version_id": page.version_id,
                "payload": page.model_dump_json(),
            },
        )

        self.db.commit()

        return page

    def get(self, page_id: UUID) -> Page | None:
        result = self.db.execute(
            text("""
                SELECT payload
                FROM pages
                WHERE page_id = :page_id
            """),
            {
                "page_id": page_id
            },
        ).scalar_one_or_none()

        if result is None:
            return None

        return Page.model_validate(result)

    def list_by_version(
        self,
        version_id: UUID,
    ) -> list[Page]:

        results = self.db.execute(
            text("""
                SELECT payload
                FROM pages
                WHERE version_id = :version_id
                ORDER BY (payload->>'page_number')::integer
            """),
            {
                "version_id": version_id
            },
        ).scalars()

        return [
            Page.model_validate(record)
            for record in results
        ]