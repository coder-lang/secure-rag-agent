from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class Page(BaseModel):
    """Represents one page of a PDF document version."""

    page_id: UUID = Field(
        default_factory=uuid4
    )

    document_id: UUID

    version_id: UUID

    page_number: int = Field(
        ge=1
    )

    content_hash: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[a-fA-F0-9]{64}$"
    )

    text: str

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    status: str = "active"