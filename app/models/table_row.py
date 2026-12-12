from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator


class TableRow(BaseModel):
    """Represents one row extracted from a PDF table."""

    row_id: UUID = Field(
        default_factory=uuid4
    )

    table_id: UUID

    document_id: UUID

    version_id: UUID

    page_id: UUID

    row_index: int = Field(
        ge=0
    )

    cell_values: list[str] = Field(
        min_length=1
    )

    row_span: int = Field(
        default=1,
        ge=1
    )

    column_spans: list[int] = Field(
        default_factory=list
    )

    content_hash: str = Field(
        pattern=r"^[a-fA-F0-9]{64}$"
    )

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    status: str = "active"

    @model_validator(mode="after")
    def validate_row(self):

        if self.column_spans:

            if len(self.column_spans) != len(self.cell_values):
                raise ValueError(
                    "column_spans must match the number of cell values"
                )

            if any(span < 1 for span in self.column_spans):
                raise ValueError(
                    "Every column span must be at least 1"
                )

        return self