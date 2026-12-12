from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator


class ResourceType(str, Enum):
    DOCUMENT = "document"
    PAGE = "page"
    CHUNK = "chunk"
    INFORMATION = "information"


class PermissionAction(str, Enum):
    READ = "read"
    UPLOAD = "upload"
    UPDATE = "update"
    DELETE = "delete"
    MANAGE_PERMISSIONS = "manage_permissions"


class PrincipalType(str, Enum):
    USER = "user"
    ROLE = "role"


class PermissionEffect(str, Enum):
    ALLOW = "allow"
    DENY = "deny"


class Permission(BaseModel):
    """Represents one access-control permission rule."""

    permission_id: UUID = Field(
        default_factory=uuid4
    )

    principal_type: PrincipalType

    principal_id: str = Field(
        min_length=1
    )

    resource_type: ResourceType

    resource_id: str = Field(
        min_length=1
    )

    action: PermissionAction

    effect: PermissionEffect = PermissionEffect.DENY

    department: str | None = None

    classification: str | None = None

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_expiration(self):

        if (
            self.expires_at is not None
            and self.expires_at <= self.created_at
        ):
            raise ValueError(
                "expires_at must be later than created_at"
            )

        return self