from datetime import datetime, timezone
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class Role(BaseModel):
    """Represents one role in the RBAC system."""

    role_id: UUID = Field(
        default_factory=uuid4
    )

    role_name: str = Field(
        min_length=1,
        max_length=100
    )

    description: str | None = None

    department: str | None = None

    is_active: bool = True

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
