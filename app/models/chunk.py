from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class Chunk(BaseModel):
    """Represents one searchable text chunk from a PDF page."""

    chunk_id: UUID = Field(
        default_factory=uuid4
    )

    document_id: UUID

    version_id: UUID

    page_id: UUID

    chunk_index: int = Field(
        ge=0
    )

    text: str = Field(
        min_length=1
    )

    content_hash: str = Field(
        pattern=r"^[a-fA-F0-9]{64}$"
    )

    embedding_schema_id: str = Field(
        min_length=1
    )

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    status: str = "active"

    classification: str = "restricted"

    classification_status: str = "verified"

    information_ids: list[str] = Field(default_factory=list)
