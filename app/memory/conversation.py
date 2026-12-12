from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class Conversation(BaseModel):
    """Represents one conversation owned by a user."""

    conversation_id: UUID = Field(
        default_factory=uuid4
    )

    user_id: UUID

    title: str = Field(
        default="New Conversation",
        min_length=1,
        max_length=200
    )

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    is_active: bool = True