from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class DocumentVersion(BaseModel):
    """Represents one version of a PDF document."""

    version_id: UUID = Field(
        default_factory=uuid4
    )

    document_id: UUID

    version_number: int = Field(
        ge=1
    )

    file_hash: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[a-fA-F0-9]{64}$"
    )

    storage_path: str = Field(
        min_length=1
    )

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    status: str = "pending"