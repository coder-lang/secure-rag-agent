from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import text

from app.models.user import User
from app.models.role import Role
from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)

from app.authorization.role_checker import RoleChecker
from app.authorization.permission_filter import PermissionFilter


class AuthorizationService:
    """
    Resolves and verifies current RAG content permissions.

    PostgreSQL is the authoritative permission source.
    ChromaDB metadata is not trusted for authorization.
    """

    def __init__(
        self,
        session_factory,
    ):
        self.session_factory = session_factory
        self.role_checker = RoleChecker()
        self.permission_filter = PermissionFilter()

    def _load_user(self, db, user_id: UUID) -> User:

        payload = db.execute(
            text("""
                SELECT payload
                FROM users
                WHERE user_id = :user_id
            """),
            {"user_id": user_id},
        ).scalar_one_or_none()

        if payload is None:
            raise PermissionError("User not found")

        user = User.model_validate(payload)

        if not user.is_active:
            raise PermissionError("User is inactive")

        return user

    def _load_roles(self, db, user_id: UUID) -> list:
        rows = db.execute(
            text("""
                SELECT r.payload
                FROM roles r
                JOIN user_roles ur
                  ON ur.role_id = r.role_id
                WHERE ur.user_id = :user_id
            """),
            {"user_id": user_id},
        ).scalars().all()

        return [
            Role.model_validate(row)
            for row in rows
        ]

    def _load_permissions(self, db) -> list:
        rows = db.execute(
            text("""
                SELECT payload
                FROM permissions
            """)
        ).scalars().all()

        return [
            Permission.model_validate(row)
            for row in rows
        ]

    def _load_chunks(self, db) -> list:
        rows = db.execute(
            text("""
                SELECT
                    c.payload AS chunk_payload,
                    p.payload AS page_payload,
                    d.payload AS document_payload,
                    v.payload AS version_payload
                FROM chunks c
                JOIN pages p
                  ON p.page_id = c.page_id
                 AND p.document_id = c.document_id
                 AND p.version_id = c.version_id
                JOIN document_versions v
                  ON v.version_id = c.version_id
                 AND v.document_id = c.document_id
                JOIN documents d
                  ON d.document_id = c.document_id
            """)
        ).mappings().all()

        chunks = []

        for row in rows:

            chunk = dict(row["chunk_payload"])
            page = row["page_payload"]
            document = row["document_payload"]
            version = row["version_payload"]

            # Fail closed for inactive or unpublished content.
            if chunk.get("status") != "active":
                continue

            if page.get("status") != "active":
                continue

            if document.get("status") != "active":
                continue

            if version.get("status") != "active":
                continue

            # These fields must come from trusted
            # ingestion/classification records.
            if "classification" not in chunk:
                continue

            if "information_ids" not in chunk:
                continue

            if chunk.get("classification_status") != "verified":
                continue

            if not isinstance(chunk["information_ids"], list):
                continue

            chunks.append(chunk)

        return chunks

    def _authorized_ids(
        self,
        db,
        user_id: UUID,
    ) -> set[str]:
        user = self._load_user(db, user_id)

        roles = self._load_roles(
            db,
            user_id,
        )

        active_roles = self.role_checker.get_active_roles(
            user,
            roles,
        )

        role_ids = [
            role.role_id
            for role in active_roles
        ]

        permissions = self._load_permissions(db)

        chunks = self._load_chunks(db)

        authorized = self.permission_filter.authorized_chunk_ids(
            user_id=user.user_id,
            role_ids=role_ids,
            chunks=chunks,
            permissions=permissions,
            department=user.department,
        )

        return set(authorized)

    def get_authorized_chunk_ids(
        self,
        user_id: UUID,
    ) -> list:
        """
        Return chunks the user may currently access.
        """

        with self.session_factory() as db:

            authorized = self._authorized_ids(
                db,
                user_id,
            )

            return sorted(authorized)

    def verify_source_ids(
        self,
        user_id: UUID,
        source_chunk_ids: list[UUID],
    ) -> bool:
        """
        Recheck source permissions against PostgreSQL.
        """

        with self.session_factory.begin() as db:

            authorized = self._authorized_ids(
                db,
                user_id,
            )

            requested = {
                str(chunk_id)
                for chunk_id in source_chunk_ids
            }

            allowed = requested.issubset(authorized)
            self._record_access_check(db, user_id, PermissionAction.READ.value,
                                      ResourceType.CHUNK.value,
                                      ",".join(sorted(requested)), allowed)
            return allowed

    def verify_retrieved_chunks(
        self,
        user_id: UUID,
        chunks: list[dict],
    ) -> list:
        """
        Reject retrieval results containing unauthorized chunks.
        """

        if not chunks:
            return []

        unauthorized = None
        with self.session_factory.begin() as db:

            authorized = self._authorized_ids(
                db,
                user_id,
            )

            verified = []

            for chunk in chunks:

                chunk_id = str(
                    chunk.get("chunk_id", "")
                )

                if chunk_id not in authorized:
                    self._record_access_check(
                        db, user_id, PermissionAction.READ.value,
                        ResourceType.CHUNK.value, chunk_id, False,
                    )
                    unauthorized = chunk_id
                    break

                verified.append(chunk)

            if unauthorized is None:
                self._record_access_check(
                    db, user_id, PermissionAction.READ.value,
                    ResourceType.CHUNK.value,
                    ",".join(str(chunk.get("chunk_id", "")) for chunk in chunks), True,
                )
        if unauthorized is not None:
            raise PermissionError("Retrieved content is not authorized")
        return verified

    def authorize_action(
        self,
        user_id: UUID,
        action: PermissionAction,
        resource_type: ResourceType,
        resource_id: str,
        classification: str | None = None,
    ) -> bool:
        """Evaluate an explicit permission, with deny overriding allow."""
        with self.session_factory.begin() as db:
            user = self._load_user(db, user_id)
            roles = self.role_checker.get_active_roles(
                user, self._load_roles(db, user_id)
            )
            role_ids = {str(role.role_id) for role in roles}
            now = datetime.now(timezone.utc)
            applicable = []
            for permission in self._load_permissions(db):
                if permission.action != action:
                    continue
                if permission.resource_type != resource_type:
                    continue
                if permission.resource_id != resource_id and not (
                    permission.resource_id == "*"
                    and action in {
                        PermissionAction.UPLOAD,
                        PermissionAction.MANAGE_PERMISSIONS,
                    }
                ):
                    continue
                if permission.expires_at and permission.expires_at <= now:
                    continue
                if permission.department and permission.department != user.department:
                    continue
                if permission.classification is not None and permission.classification != classification:
                    continue
                principal_match = (
                    permission.principal_id == str(user_id)
                    if permission.principal_type == PrincipalType.USER
                    else permission.principal_id in role_ids
                )
                if principal_match:
                    applicable.append(permission)

            allowed = (
                False if any(rule.effect == PermissionEffect.DENY for rule in applicable)
                else any(rule.effect == PermissionEffect.ALLOW for rule in applicable)
            )
            self._record_access_check(db, user_id, action.value,
                                      resource_type.value, resource_id, allowed)
            return allowed

    @staticmethod
    def _record_access_check(db, user_id: UUID, action: str,
                             resource_type: str, resource_id: str,
                             allowed: bool) -> None:
        from uuid import uuid4
        import json

        event_id, request_id = uuid4(), uuid4()
        payload = {
            "event_id": str(event_id), "request_id": str(request_id),
            "action": "authorization_check",
            "permission_action": action, "resource_type": resource_type,
            "resource_id": resource_id,
            "outcome": "allowed" if allowed else "denied",
            "occurred_at": datetime.now(timezone.utc).isoformat(),
        }
        db.execute(text("""
            INSERT INTO audit_events(event_id,request_id,actor_user_id,payload)
            VALUES(:event,:request,:user,CAST(:payload AS JSONB))
        """), {"event": event_id, "request": request_id, "user": user_id,
                "payload": json.dumps(payload)})

    def require_action(
        self,
        user_id: UUID,
        action: PermissionAction,
        resource_type: ResourceType,
        resource_id: str,
        classification: str | None = None,
    ) -> None:
        if not self.authorize_action(
            user_id, action, resource_type, resource_id, classification
        ):
            raise PermissionError("Action is not authorized")

    def has_explicit_deny(
        self,
        user_id: UUID,
        action: PermissionAction,
        resource_type: ResourceType,
        resource_id: str,
        classification: str | None = None,
    ) -> bool:
        """Check a child resource for a deny that narrows parent access."""
        with self.session_factory() as db:
            user = self._load_user(db, user_id)
            roles = self.role_checker.get_active_roles(
                user, self._load_roles(db, user_id)
            )
            role_ids = {str(role.role_id) for role in roles}
            now = datetime.now(timezone.utc)
            for permission in self._load_permissions(db):
                if permission.effect != PermissionEffect.DENY:
                    continue
                if permission.action != action or permission.resource_type != resource_type:
                    continue
                if permission.resource_id != resource_id:
                    continue
                if permission.expires_at and permission.expires_at <= now:
                    continue
                if permission.department and permission.department != user.department:
                    continue
                if permission.classification is not None and permission.classification != classification:
                    continue
                principal_match = (
                    permission.principal_id == str(user_id)
                    if permission.principal_type == PrincipalType.USER
                    else permission.principal_id in role_ids
                )
                if principal_match:
                    return True
            return False

    def can_read_document(self, user_id: UUID, document_id: UUID) -> bool:
        try:
            return self.authorize_action(
                user_id,
                PermissionAction.READ,
                ResourceType.DOCUMENT,
                str(document_id),
                classification="restricted",
            )
        except PermissionError:
            return False
