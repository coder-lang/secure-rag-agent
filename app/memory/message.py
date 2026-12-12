from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class MessageRole(str, Enum):
    USER = "user"
    ASSISTANT = "assistant"


class Message(BaseModel):
    """Represents one message in a conversation."""

    message_id: UUID = Field(
        default_factory=uuid4
    )

    conversation_id: UUID

    role: MessageRole

    content: str = Field(
        min_length=1
    )

    source_chunk_ids: list[UUID] = Field(
        default_factory=list
    )

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )