from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator


class TableStatus(str, Enum):
    EXTRACTED = "extracted"
    VALIDATED = "validated"
    FAILED = "failed"


class Table(BaseModel):
    """Represents one logical table extracted from a PDF."""

    table_id: UUID = Field(
        default_factory=uuid4
    )

    document_id: UUID

    version_id: UUID

    title: str | None = None

    column_headers: list[str] = Field(
        default_factory=list
    )

    start_page: int = Field(
        ge=1
    )

    end_page: int = Field(
        ge=1
    )

    total_rows: int = Field(
        default=0,
        ge=0
    )

    total_columns: int = Field(
        default=0,
        ge=0
    )

    has_merged_cells: bool = False

    spans_multiple_pages: bool = False

    status: TableStatus = TableStatus.EXTRACTED

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @model_validator(mode="after")
    def validate_table(self):

        if self.end_page < self.start_page:
            raise ValueError(
                "end_page cannot be smaller than start_page"
            )

        if self.column_headers and (
            len(self.column_headers) != self.total_columns
        ):
            raise ValueError(
                "Number of column headers must match total_columns"
            )

        if self.spans_multiple_pages != (
            self.end_page > self.start_page
        ):
            raise ValueError(
                "spans_multiple_pages must match the page range"
            )

        return self