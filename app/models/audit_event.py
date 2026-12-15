from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator


class AuditAction(str, Enum):
    DOCUMENT_UPLOAD = "document_upload"
    DOCUMENT_UPDATE = "document_update"
    DOCUMENT_DELETE = "document_delete"

    PAGE_DELETE = "page_delete"
    CHUNK_DELETE = "chunk_delete"
    CHUNK_UPDATE = "chunk_update"
    CHUNK_RESTORE = "chunk_restore"
    CHUNK_REINDEX = "chunk_reindex"

    DOCUMENT_READ = "document_read"
    DOCUMENT_DOWNLOAD = "document_download"

    PERMISSION_CREATE = "permission_create"
    PERMISSION_UPDATE = "permission_update"
    PERMISSION_DELETE = "permission_delete"

    INDEXING_START = "indexing_start"
    INDEXING_COMPLETE = "indexing_complete"
    INDEXING_FAILED = "indexing_failed"

    ACCESS_CHECK = "access_check"


class AuditOutcome(str, Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    DENIED = "denied"


class AuditResourceType(str, Enum):
    DOCUMENT = "document"
    PAGE = "page"
    CHUNK = "chunk"
    PERMISSION = "permission"
    INDEXING_JOB = "indexing_job"


class AuditEvent(BaseModel):
    """Represents one auditable action in the RAG application."""

    event_id: UUID = Field(
        default_factory=uuid4
    )

    request_id: UUID

    actor_user_id: UUID | None = None

    action: AuditAction

    resource_type: AuditResourceType

    resource_id: UUID

    outcome: AuditOutcome

    reason_code: str | None = Field(
        default=None,
        max_length=100
    )

    occurred_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @model_validator(mode="after")
    def validate_event(self):

        if self.occurred_at.tzinfo is None:
            raise ValueError(
                "occurred_at must include timezone information"
            )

        if (
            self.outcome in {
                AuditOutcome.FAILURE,
                AuditOutcome.DENIED
            }
            and not self.reason_code
        ):
            raise ValueError(
                "Failed or denied events require a reason_code"
            )

        return self