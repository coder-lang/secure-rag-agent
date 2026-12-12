from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator


class LayoutElementType(str, Enum):
    """Supported PDF layout element types."""

    TITLE = "title"
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    TABLE = "table"
    LIST = "list"
    LIST_ITEM = "list_item"
    IMAGE = "image"
    CAPTION = "caption"
    HEADER = "header"
    FOOTER = "footer"
    PAGE_NUMBER = "page_number"


class BoundingBox(BaseModel):
    """Position of an element on a PDF page."""

    x0: float = Field(ge=0)
    y0: float = Field(ge=0)
    x1: float = Field(ge=0)
    y1: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_coordinates(self):

        if self.x1 <= self.x0:
            raise ValueError(
                "x1 must be greater than x0"
            )

        if self.y1 <= self.y0:
            raise ValueError(
                "y1 must be greater than y0"
            )

        return self


class LayoutElement(BaseModel):
    """Represents one layout element extracted from a PDF."""

    element_id: UUID = Field(
        default_factory=uuid4
    )

    document_id: UUID

    version_id: UUID

    page_id: UUID

    page_number: int = Field(
        ge=1
    )

    element_type: LayoutElementType

    reading_order: int = Field(
        ge=0
    )

    bounding_box: BoundingBox | None = None

    text: str = ""

    heading_level: int | None = Field(
        default=None,
        ge=1,
        le=6
    )

    parent_element_id: UUID | None = None

    table_id: UUID | None = None

    content_hash: str = Field(
        pattern=r"^[a-fA-F0-9]{64}$"
    )

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @model_validator(mode="after")
    def validate_element(self):

        if (
            self.heading_level is not None
            and self.element_type != LayoutElementType.HEADING
        ):
            raise ValueError(
                "heading_level is only valid for heading elements"
            )

        if (
            self.table_id is not None
            and self.element_type != LayoutElementType.TABLE
        ):
            raise ValueError(
                "table_id is only valid for table elements"
            )

        return self