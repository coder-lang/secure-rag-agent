"""Provision an Entra identity without creating a default administrator."""

import argparse
from uuid import UUID, uuid4

from sqlalchemy import text

from app.metadata_db.postgres_connection import SessionLocal
from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)
from app.models.user import User


def provision(args: argparse.Namespace) -> UUID:
    object_id = UUID(args.entra_object_id)
    tenant_id = UUID(args.entra_tenant_id)
    role_ids = [UUID(value) for value in args.role_id]
    user = User(
        entra_object_id=object_id,
        entra_tenant_id=tenant_id,
        username=args.username,
        email=args.email,
        department=args.department,
        role_ids=role_ids,
    )

    with SessionLocal.begin() as db:
        if db.execute(
            text("SELECT 1 FROM users WHERE entra_tenant_id=:tenant AND entra_object_id=:object"),
            {"tenant": tenant_id, "object": object_id},
        ).scalar_one_or_none():
            raise ValueError("This Entra identity is already provisioned")

        db.execute(
            text("INSERT INTO users (user_id, entra_object_id, entra_tenant_id, payload) VALUES (:id, :object, :tenant, CAST(:payload AS JSONB))"),
            {
                "id": user.user_id,
                "object": object_id,
                "tenant": tenant_id,
                "payload": user.model_dump_json(),
            },
        )
        db.execute(
            text("""
                INSERT INTO auth_identities(identity_id, provider, subject, user_id)
                VALUES (:identity, 'entra', :subject, :user)
                ON CONFLICT (provider, subject) DO NOTHING
            """),
            {"identity": uuid4(),
             "subject": f"{tenant_id}:{object_id}", "user": user.user_id},
        )

        for role_id in role_ids:
            if db.execute(
                text("SELECT 1 FROM roles WHERE role_id=:id"),
                {"id": role_id},
            ).scalar_one_or_none() is None:
                raise ValueError(f"Role does not exist: {role_id}")
            db.execute(
                text("INSERT INTO user_roles (user_id, role_id) VALUES (:user, :role)"),
                {"user": user.user_id, "role": role_id},
            )

        requested_permissions = []
        if args.allow_upload:
            requested_permissions.append(Permission(
                principal_type=PrincipalType.USER,
                principal_id=str(user.user_id),
                resource_type=ResourceType.DOCUMENT,
                resource_id="*",
                action=PermissionAction.UPLOAD,
                effect=PermissionEffect.ALLOW,
            ))
        if args.global_permission_manager:
            requested_permissions.append(Permission(
                principal_type=PrincipalType.USER,
                principal_id=str(user.user_id),
                resource_type=ResourceType.DOCUMENT,
                resource_id="*",
                action=PermissionAction.MANAGE_PERMISSIONS,
                effect=PermissionEffect.ALLOW,
            ))

        for permission in requested_permissions:
            db.execute(
                text("INSERT INTO permissions (permission_id, principal_type, principal_id, payload) VALUES (:id, :type, :principal, CAST(:payload AS JSONB))"),
                {
                    "id": permission.permission_id,
                    "type": permission.principal_type.value,
                    "principal": permission.principal_id,
                    "payload": permission.model_dump_json(),
                },
            )

    return user.user_id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entra-object-id", required=True)
    parser.add_argument("--entra-tenant-id", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--email")
    parser.add_argument("--department")
    parser.add_argument("--role-id", action="append", default=[])
    parser.add_argument("--allow-upload", action="store_true")
    parser.add_argument("--global-permission-manager", action="store_true")
    args = parser.parse_args()
    user_id = provision(args)
    print(f"Provisioned user {user_id}")


if __name__ == "__main__":
    main()
