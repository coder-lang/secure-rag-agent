from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent


class AuditRepository:
    """Handles PostgreSQL persistence for audit events."""

    def __init__(self, db: Session):
        self.db = db

    def create(self, event: AuditEvent) -> AuditEvent:
        self.db.execute(
            text("""
                INSERT INTO audit_events (
                    event_id,
                    request_id,
                    actor_user_id,
                    payload
                )
                VALUES (
                    :event_id,
                    :request_id,
                    :actor_user_id,
                    CAST(:payload AS JSONB)
                )
            """),
            {
                "event_id": event.event_id,
                "request_id": event.request_id,
                "actor_user_id": event.actor_user_id,
                "payload": event.model_dump_json(),
            },
        )

        self.db.commit()

        return event

    def list_by_request(
        self,
        request_id: UUID,
    ) -> list:
        results = self.db.execute(
            text("""
                SELECT payload
                FROM audit_events
                WHERE request_id = :request_id
                ORDER BY (payload->>'occurred_at')::timestamptz
            """),
            {
                "request_id": request_id
            },
        ).scalars()

        return [
            AuditEvent.model_validate(record)
            for record in results
        ]