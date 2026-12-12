from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.permission import Permission


class PermissionRepository:
    """Handles PostgreSQL persistence for permission rules."""

    def __init__(self, db: Session):
        self.db = db

    def create(self, permission: Permission) -> Permission:
        self.db.execute(
            text("""
                INSERT INTO permissions (
                    permission_id,
                    principal_type,
                    principal_id,
                    payload
                )
                VALUES (
                    :permission_id,
                    :principal_type,
                    :principal_id,
                    CAST(:payload AS JSONB)
                )
            """),
            {
                "permission_id": permission.permission_id,
                "principal_type": permission.principal_type.value,
                "principal_id": permission.principal_id,
                "payload": permission.model_dump_json(),
            },
        )

        self.db.commit()

        return permission

    def list_by_principal(
        self,
        principal_type: str,
        principal_id: str,
    ) -> list:
        results = self.db.execute(
            text("""
                SELECT payload
                FROM permissions
                WHERE principal_type = :principal_type
                  AND principal_id = :principal_id
            """),
            {
                "principal_type": principal_type,
                "principal_id": principal_id,
            },
        ).scalars()

        return [
            Permission.model_validate(record)
            for record in results
        ]

    def delete(self, permission_id: UUID) -> bool:
        result = self.db.execute(
            text("""
                DELETE FROM permissions
                WHERE permission_id = :permission_id
            """),
            {
                "permission_id": permission_id
            },
        )

        self.db.commit()

        return result.rowcount > 0