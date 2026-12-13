"""Add a username/password login to an existing internal user."""

import argparse
import getpass
from uuid import UUID, uuid4

from argon2 import PasswordHasher, Type
from sqlalchemy import text

from app.authentication.custom_auth import USERNAME_PATTERN
from app.metadata_db.postgres_connection import SessionLocal


def link(user_id: UUID, username: str, password: str) -> None:
    normalized = username.strip().casefold()
    if not USERNAME_PATTERN.fullmatch(normalized):
        raise ValueError("Username must be 3-100 characters: letters, digits, '.', '_' or '-'")
    if len(password) < 12 or len(password) > 128:
        raise ValueError("Password must be between 12 and 128 characters")
    hasher = PasswordHasher(type=Type.ID)
    with SessionLocal.begin() as db:
        if db.execute(text("SELECT 1 FROM users WHERE user_id=:id"),
                      {"id": user_id}).scalar_one_or_none() is None:
            raise ValueError("Internal user not found")
        if db.execute(text("SELECT 1 FROM custom_credentials WHERE user_id=:id"),
                      {"id": user_id}).scalar_one_or_none():
            raise ValueError("Internal user already has custom credentials")
        if db.execute(text("SELECT 1 FROM custom_credentials WHERE username_normalized=:username"),
                      {"username": normalized}).scalar_one_or_none():
            raise ValueError("Username already exists")
        owner = db.execute(text("""
            SELECT user_id FROM auth_identities
            WHERE provider='custom' AND subject=:subject
        """), {"subject": str(user_id)}).scalar_one_or_none()
        if owner is not None and UUID(str(owner)) != user_id:
            raise ValueError("Custom identity is linked to another internal user")
        db.execute(text("""
            INSERT INTO custom_credentials(user_id,username_normalized,password_hash)
            VALUES(:user,:username,:hash)
        """), {"user": user_id, "username": normalized,
                "hash": hasher.hash(password)})
        db.execute(text("""
            INSERT INTO auth_identities(identity_id,provider,subject,user_id)
            VALUES(:identity,'custom',:subject,:user)
            ON CONFLICT(provider,subject) DO NOTHING
        """), {"identity": uuid4(), "subject": str(user_id), "user": user_id})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", required=True, type=UUID)
    parser.add_argument("--username", required=True)
    args = parser.parse_args()
    password = getpass.getpass("New custom-auth password: ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        raise SystemExit("Passwords do not match")
    link(args.user_id, args.username, password)
    print("Custom credentials linked.")


if __name__ == "__main__":
    main()
