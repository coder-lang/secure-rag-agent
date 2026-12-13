from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, EmailStr


class User(BaseModel):
    """Represents one registered user of the RAG application."""

    user_id: UUID = Field(
        default_factory=uuid4
    )

    entra_object_id: UUID | None = None

    entra_tenant_id: UUID | None = None

    username: str = Field(
        min_length=1,
        max_length=100
    )

    email: EmailStr | None = None

    department: str | None = None

    role_ids: list[UUID] = Field(
        default_factory=list
    )

    is_active: bool = True

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
