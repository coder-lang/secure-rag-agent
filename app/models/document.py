from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class Document(BaseModel):
    """Represents one logical PDF document."""

    document_id: UUID = Field(
        default_factory=uuid4
    )

    filename: str = Field(
        min_length=1
    )

    file_hash: str = Field(
        min_length=64,
        max_length=64
    )

    uploaded_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    classification: str = "restricted"

    status: str = "pending"

    # "folder" marks documents managed by the PDF folder synchronizer.
    source: str = "upload"
