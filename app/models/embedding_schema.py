from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class EmbeddingSchema(BaseModel):
    """Defines embedding, layout extraction, and chunking configuration."""

    # Identification
    schema_id: str = Field(min_length=1)
    schema_version: int = Field(ge=1)

    # Embedding configuration
    embedding_provider: str = Field(min_length=1)
    embedding_model: str = Field(min_length=1)
    embedding_dimensions: int = Field(gt=0)

    # Chunking configuration
    chunk_size: int = Field(gt=0)
    chunk_overlap: int = Field(ge=0)

    chunking_strategy: Literal[
        "fixed",
        "semantic",
        "page_aware",
        "layout_aware_hierarchical"
    ] = "layout_aware_hierarchical"

    # Layout extraction
    layout_parser: str = "docling"
    layout_parser_version: str = Field(min_length=1)

    # Table preservation
    preserve_table_headers: bool = True
    preserve_row_boundaries: bool = True
    enable_multipage_tables: bool = True

    # Hierarchical retrieval
    enable_parent_child_retrieval: bool = True

    # Vector database configuration
    similarity_metric: Literal[
        "cosine",
        "l2",
        "ip"
    ] = "cosine"

    collection_name: str = Field(min_length=1)

    # Metadata
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @model_validator(mode="after")
    def validate_chunking(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                "chunk_overlap must be smaller than chunk_size"
            )

        return self