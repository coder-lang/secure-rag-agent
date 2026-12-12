from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator


class IndexingStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class IndexingJob(BaseModel):
    """Represents one PDF indexing operation."""

    job_id: UUID = Field(
        default_factory=uuid4
    )

    document_id: UUID

    version_id: UUID

    status: IndexingStatus = IndexingStatus.PENDING

    total_pages: int = Field(
        default=0,
        ge=0
    )

    processed_pages: int = Field(
        default=0,
        ge=0
    )

    total_chunks: int = Field(
        default=0,
        ge=0
    )

    indexed_chunks: int = Field(
        default=0,
        ge=0
    )

    error_message: str | None = None

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    started_at: datetime | None = None

    completed_at: datetime | None = None

    @model_validator(mode="after")
    def validate_progress(self):

        if self.processed_pages > self.total_pages:
            raise ValueError(
                "processed_pages cannot exceed total_pages"
            )

        if self.indexed_chunks > self.total_chunks:
            raise ValueError(
                "indexed_chunks cannot exceed total_chunks"
            )

        return self