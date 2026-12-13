"""Link a verified Entra identity to an existing internal user.

Run only after verifying the Entra object ID out of band. This deliberately
does not merge users by matching email addresses.
"""

import argparse
from uuid import UUID, uuid4

from sqlalchemy import text

from app.metadata_db.postgres_connection import SessionLocal
from app.models.user import User


def link(user_id: UUID, tenant_id: UUID, object_id: UUID) -> None:
    subject = f"{tenant_id}:{object_id}"
    with SessionLocal.begin() as db:
        user_payload = db.execute(
            text("SELECT payload FROM users WHERE user_id=:user FOR UPDATE"),
            {"user": user_id},
        ).scalar_one_or_none()
        if user_payload is None:
            raise ValueError("Internal user not found")
        owner = db.execute(text("""
            SELECT user_id FROM auth_identities
            WHERE provider='entra' AND subject=:subject
        """), {"subject": subject}).scalar_one_or_none()
        if owner is not None and UUID(str(owner)) != user_id:
            raise ValueError("Entra identity is already linked to another user")
        legacy_owner = db.execute(text("""
            SELECT user_id FROM users
            WHERE entra_tenant_id=:tenant AND entra_object_id=:object
        """), {"tenant": tenant_id, "object": object_id}).scalar_one_or_none()
        if legacy_owner is not None and UUID(str(legacy_owner)) != user_id:
            raise ValueError("Entra identity is already assigned to another user")
        user = User.model_validate(user_payload)
        if user.entra_tenant_id not in (None, tenant_id) or user.entra_object_id not in (None, object_id):
            raise ValueError("Internal user already has a different Entra identity")
        linked_user = user.model_copy(update={
            "entra_tenant_id": tenant_id,
            "entra_object_id": object_id,
        })
        db.execute(text("""
            UPDATE users SET entra_tenant_id=:tenant,entra_object_id=:object,
              payload=CAST(:payload AS JSONB) WHERE user_id=:user
        """), {"tenant": tenant_id, "object": object_id,
                "payload": linked_user.model_dump_json(), "user": user_id})
        db.execute(text("""
            INSERT INTO auth_identities(identity_id,provider,subject,user_id)
            VALUES(:identity,'entra',:subject,:user)
            ON CONFLICT(provider,subject) DO NOTHING
        """), {"identity": uuid4(), "subject": subject, "user": user_id})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True, type=UUID)
    parser.add_argument("--entra-tenant-id", required=True, type=UUID)
    parser.add_argument("--entra-object-id", required=True, type=UUID)
    args = parser.parse_args()
    link(args.user_id, args.entra_tenant_id, args.entra_object_id)
    print("Entra identity linked.")


if __name__ == "__main__":
    main()
