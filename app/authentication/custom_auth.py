"""Username/password authentication backed by PostgreSQL."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import HTTPException, status
from jwt import InvalidTokenError
from sqlalchemy import text

from app.config import settings
from app.metadata_db.postgres_connection import SessionLocal
from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)
from app.models.role import Role
from app.models.user import User

USERNAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]{2,99}")
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


class CustomAuthService:
    ISSUER = "secure-rag-chatbot/custom-auth"
    AUDIENCE = "secure-rag-chatbot-api"
    MAX_LOGIN_FAILURES = 10
    LOGIN_WINDOW = timedelta(minutes=15)
    ACCESS_TOKEN_TYPE = "custom-access+jwt"

    def __init__(self, session_factory=SessionLocal):
        self.session_factory = session_factory
        self.password_hasher = PasswordHasher(type=Type.ID)
        self._dummy_hash = self.password_hasher.hash(
            "dummy-password-for-timing-equalization"
        )

    @staticmethod
    def normalize_username(username: str) -> str:
        return username.strip().casefold()

    @staticmethod
    def _digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def _audit(db, event: str, *, user_id: UUID | None = None,
               outcome: str, metadata: dict | None = None) -> None:
        event_id, request_id = uuid4(), uuid4()
        payload = {
            "event_id": str(event_id), "request_id": str(request_id),
            "action": event, "outcome": outcome,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "metadata": metadata or {},
        }
        db.execute(text("""
            INSERT INTO audit_events (event_id, request_id, actor_user_id, payload)
            VALUES (:event_id, :request_id, :user_id, CAST(:payload AS JSONB))
        """), {"event_id": event_id, "request_id": request_id,
                "user_id": user_id, "payload": json.dumps(payload)})

    def record_auth_event(self, event: str, *, user_id: UUID | None = None,
                          outcome: str, provider: str) -> None:
        with self.session_factory.begin() as db:
            self._audit(db, event, user_id=user_id, outcome=outcome,
                        metadata={"provider": provider})

    def _hash_new_password(self, password: str) -> str:
        if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
            raise ValueError(
                f"Password must be between {MIN_PASSWORD_LENGTH} and "
                f"{MAX_PASSWORD_LENGTH} characters"
            )
        return self.password_hasher.hash(password)

    def _insert_user(self, db, username: str, password: str, *,
                     role_ids: list[UUID], allow_upload: bool) -> UUID:
        normalized = self.normalize_username(username)
        if not USERNAME_PATTERN.fullmatch(normalized):
            raise ValueError(
                "Username must be 3-100 characters: letters, digits, '.', '_' or '-'"
            )
        password_hash = self._hash_new_password(password)
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                   {"key": f"username:{normalized}"})
        if db.execute(text("""
            SELECT 1 FROM custom_credentials WHERE username_normalized=:username
        """), {"username": normalized}).scalar_one_or_none():
            raise ValueError("Username already exists")
        user = User(username=normalized, role_ids=role_ids)
        db.execute(text("""
            INSERT INTO users(user_id,entra_object_id,entra_tenant_id,payload)
            VALUES(:id,NULL,NULL,CAST(:payload AS JSONB))
        """), {"id": user.user_id, "payload": user.model_dump_json()})
        for role_id in role_ids:
            db.execute(text("INSERT INTO user_roles(user_id,role_id) VALUES(:user,:role)"),
                       {"user": user.user_id, "role": role_id})
        db.execute(text("""
            INSERT INTO auth_identities(identity_id,provider,subject,user_id)
            VALUES(:identity,'custom',:subject,:user)
        """), {"identity": uuid4(), "subject": str(user.user_id), "user": user.user_id})
        db.execute(text("""
            INSERT INTO custom_credentials(user_id,username_normalized,password_hash)
            VALUES(:user,:username,:password_hash)
        """), {"user": user.user_id, "username": normalized,
                "password_hash": password_hash})
        if allow_upload:
            permission = Permission(
                principal_type=PrincipalType.USER, principal_id=str(user.user_id),
                resource_type=ResourceType.DOCUMENT, resource_id="*",
                action=PermissionAction.UPLOAD, effect=PermissionEffect.ALLOW,
            )
            db.execute(text("""
                INSERT INTO permissions(permission_id,principal_type,principal_id,payload)
                VALUES(:id,:type,:principal,CAST(:payload AS JSONB))
            """), {"id": permission.permission_id,
                    "type": permission.principal_type.value,
                    "principal": permission.principal_id,
                    "payload": permission.model_dump_json()})
        return user.user_id

    def ensure_initial_admin(self, username: str, password: str) -> bool:
        """Create the first administrator. Never modifies an existing account."""
        with self.session_factory.begin() as db:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtext('initial-admin'))"))
            if db.execute(text("""
                SELECT 1 FROM user_roles ur JOIN roles r USING(role_id)
                WHERE lower(r.payload->>'role_name')='admin' LIMIT 1
            """)).scalar_one_or_none():
                return False
            if not username or not password:
                raise RuntimeError(
                    "No administrator exists: set INITIAL_ADMIN_USERNAME and "
                    "INITIAL_ADMIN_PASSWORD"
                )
            role_row = db.execute(text("""
                SELECT payload FROM roles
                WHERE lower(payload->>'role_name')='admin' LIMIT 1
            """)).scalar_one_or_none()
            if role_row is None:
                role = Role(role_name="admin", description="Application administrator")
                db.execute(text("""
                    INSERT INTO roles(role_id,payload) VALUES(:id,CAST(:payload AS JSONB))
                """), {"id": role.role_id, "payload": role.model_dump_json()})
            else:
                role = Role.model_validate(role_row)
                if not role.is_active:
                    raise RuntimeError("The admin role is inactive")
            user_id = self._insert_user(db, username, password,
                                        role_ids=[role.role_id], allow_upload=True)
            self._audit(db, "initial_admin_created", user_id=user_id, outcome="success")
        return True

    def _check_login_limit(self, db, key_hash: str) -> bool:
        db.execute(text("""
            INSERT INTO auth_login_attempts(key_hash,window_started_at,failures)
            VALUES(:key,now(),0) ON CONFLICT(key_hash) DO NOTHING
        """), {"key": key_hash})
        row = db.execute(text("""
            SELECT window_started_at,failures,blocked_until
            FROM auth_login_attempts WHERE key_hash=:key FOR UPDATE
        """), {"key": key_hash}).mappings().one()
        now = datetime.now(timezone.utc)
        if row["blocked_until"] and row["blocked_until"] > now:
            return False
        if row["window_started_at"] < now - self.LOGIN_WINDOW:
            db.execute(text("""
                UPDATE auth_login_attempts SET window_started_at=now(),failures=0,
                    blocked_until=NULL WHERE key_hash=:key
            """), {"key": key_hash})
        return True

    def login(self, username: str, password: str, client_ip: str) -> dict:
        normalized = self.normalize_username(username)
        rate_key = self._digest(f"{normalized}\0{client_ip}")
        denied = False
        pair = None
        with self.session_factory.begin() as db:
            if not self._check_login_limit(db, rate_key):
                self._audit(db, "login", outcome="denied", metadata={"reason": "rate_limited"})
                denied = True
            else:
                row = db.execute(text("""
                SELECT c.user_id,c.password_hash,u.payload
                FROM custom_credentials c JOIN users u USING(user_id)
                WHERE c.username_normalized=:username
            """), {"username": normalized}).mappings().one_or_none()
                valid = False
                if row:
                    try:
                        valid = self.password_hasher.verify(row["password_hash"], password)
                    except (VerifyMismatchError, InvalidHashError):
                        valid = False
                else:
                    try:
                        self.password_hasher.verify(self._dummy_hash, password)
                    except VerifyMismatchError:
                        pass
                user = User.model_validate(row["payload"]) if row else None
                if not valid or user is None or not user.is_active:
                    db.execute(text("""
                    UPDATE auth_login_attempts SET failures=failures+1,
                      blocked_until=CASE WHEN failures+1 >= :max
                        THEN now()+interval '15 minutes' ELSE blocked_until END
                    WHERE key_hash=:key RETURNING failures
                """), {"max": self.MAX_LOGIN_FAILURES, "key": rate_key}).scalar_one()
                    self._audit(db, "login", user_id=user.user_id if user else None,
                                outcome="denied", metadata={"reason": "invalid_credentials"})
                    denied = True
                else:
                    db.execute(text("UPDATE auth_login_attempts SET failures=0,blocked_until=NULL WHERE key_hash=:key"),
                               {"key": rate_key})
                    self._audit(db, "login", user_id=user.user_id, outcome="success")
                    pair = self._issue_pair(db, user)
        if denied:
            if self._is_rate_limited(rate_key):
                raise HTTPException(status_code=429, detail="Too many login attempts")
            raise HTTPException(status_code=401, detail="Invalid username or password",
                                headers={"WWW-Authenticate": "Bearer"})
        return pair

    def _is_rate_limited(self, key_hash: str) -> bool:
        with self.session_factory() as db:
            row = db.execute(text("SELECT blocked_until FROM auth_login_attempts WHERE key_hash=:key"),
                             {"key": key_hash}).scalar_one_or_none()
        return bool(row and row > datetime.now(timezone.utc))

    def _issue_pair(self, db, user: User) -> dict:
        now = datetime.now(timezone.utc)
        jti = uuid4()
        expires = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        access = jwt.encode({
            "iss": self.ISSUER, "aud": self.AUDIENCE,
            "sub": str(user.user_id), "iat": now,
            "exp": expires, "jti": str(jti), "token_use": "access",
        }, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM,
           headers={"typ": self.ACCESS_TOKEN_TYPE})
        refresh = secrets.token_urlsafe(48)
        db.execute(text("""
            INSERT INTO refresh_tokens(token_id,user_id,token_hash,expires_at)
            VALUES(:id,:user,:hash,:expires)
        """), {"id": uuid4(), "user": user.user_id,
                "hash": self._digest(refresh),
                "expires": now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)})
        return {"access_token": access, "refresh_token": refresh,
                "token_type": "bearer", "expires_in": int((expires-now).total_seconds())}

    def authenticate_access_token(self, token: str) -> tuple[User, UUID]:
        try:
            claims = jwt.decode(
                token, settings.JWT_SECRET_KEY,
                algorithms=[settings.JWT_ALGORITHM], issuer=self.ISSUER,
                audience=self.AUDIENCE,
                options={"require": ["exp", "iat", "iss", "aud", "sub", "jti", "token_use"]},
            )
            if jwt.get_unverified_header(token).get("typ") != self.ACCESS_TOKEN_TYPE:
                raise InvalidTokenError("Wrong token type")
            if claims["token_use"] != "access":
                raise InvalidTokenError("Wrong token use")
            user_id, jti = UUID(claims["sub"]), UUID(claims["jti"])
        except (InvalidTokenError, ValueError, KeyError) as exc:
            raise ValueError("Invalid or expired custom access token") from exc
        with self.session_factory() as db:
            row = db.execute(text("""
                SELECT u.payload FROM users u
                JOIN auth_identities i ON i.user_id=u.user_id AND i.provider='custom'
                WHERE u.user_id=:id AND u.payload->>'is_active'='true'
                  AND NOT EXISTS(SELECT 1 FROM revoked_access_tokens r WHERE r.jti=:jti)
            """), {"id": user_id, "jti": jti}).scalar_one_or_none()
        if row is None:
            raise ValueError("Inactive or revoked custom access token")
        return User.model_validate(row), jti

    def refresh(self, token: str) -> dict:
        token_hash = self._digest(token)
        error = None
        pair = None
        with self.session_factory.begin() as db:
            row = db.execute(text("""
                SELECT r.*,u.payload FROM refresh_tokens r JOIN users u USING(user_id)
                WHERE r.token_hash=:hash FOR UPDATE
            """), {"hash": token_hash}).mappings().one_or_none()
            if row is None:
                error = "Invalid refresh token"
                self._audit(db, "refresh", outcome="denied",
                            metadata={"reason": "invalid_or_expired"})
            elif row["revoked_at"] is not None:
                db.execute(text("UPDATE refresh_tokens SET revoked_at=COALESCE(revoked_at,now()) WHERE user_id=:user"),
                           {"user": row["user_id"]})
                self._audit(db, "refresh_reuse", user_id=row["user_id"], outcome="denied")
                error = "Refresh token reuse detected"
            else:
                user = User.model_validate(row["payload"])
            if row is not None and row["revoked_at"] is None and (
                row["expires_at"] <= datetime.now(timezone.utc) or not user.is_active
            ):
                db.execute(text("UPDATE refresh_tokens SET revoked_at=now() WHERE token_id=:id"), {"id": row["token_id"]})
                error = "Invalid refresh token"
                self._audit(db, "refresh", user_id=user.user_id, outcome="denied",
                            metadata={"reason": "invalid_or_expired"})
            elif row is not None and row["revoked_at"] is None and error is None:
                pair = self._issue_pair(db, user)
                next_hash = self._digest(pair["refresh_token"])
                next_id = db.execute(text("SELECT token_id FROM refresh_tokens WHERE token_hash=:hash"),
                                     {"hash": next_hash}).scalar_one()
                db.execute(text("UPDATE refresh_tokens SET revoked_at=now(),replaced_by=:next WHERE token_id=:id"),
                           {"next": next_id, "id": row["token_id"]})
                self._audit(db, "refresh", user_id=user.user_id, outcome="success")
        if error:
            raise HTTPException(status_code=401, detail=error)
        return pair

    def logout(self, refresh_token: str | None, user_id: UUID,
               jti: UUID, access_exp: datetime) -> None:
        with self.session_factory.begin() as db:
            if refresh_token:
                db.execute(text("UPDATE refresh_tokens SET revoked_at=COALESCE(revoked_at,now()) WHERE token_hash=:hash AND user_id=:user"),
                           {"hash": self._digest(refresh_token), "user": user_id})
            db.execute(text("""
                INSERT INTO revoked_access_tokens(jti,user_id,expires_at)
                VALUES(:jti,:user,:expires) ON CONFLICT(jti) DO NOTHING
            """), {"jti": jti, "user": user_id, "expires": access_exp})
            self._audit(db, "logout", user_id=user_id, outcome="success")

    def change_password(self, user_id: UUID, current: str, new: str,
                        token_jti: UUID, token_expires_at: datetime) -> None:
        denied = False
        with self.session_factory.begin() as db:
            row = db.execute(text("SELECT password_hash FROM custom_credentials WHERE user_id=:id FOR UPDATE"),
                             {"id": user_id}).scalar_one_or_none()
            if row is None:
                raise HTTPException(status_code=400, detail="Password change unavailable")
            try:
                valid = self.password_hasher.verify(row, current)
            except (VerifyMismatchError, InvalidHashError):
                valid = False
            if not valid:
                self._audit(db, "password_change", user_id=user_id, outcome="denied")
                denied = True
            else:
                db.execute(text("UPDATE custom_credentials SET password_hash=:hash,password_changed_at=now() WHERE user_id=:id"),
                           {"hash": self._hash_new_password(new), "id": user_id})
                db.execute(text("UPDATE refresh_tokens SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL"), {"id": user_id})
                db.execute(text("""
                    INSERT INTO revoked_access_tokens(jti,user_id,expires_at)
                    VALUES(:jti,:user,:expires) ON CONFLICT(jti) DO NOTHING
                """), {"jti": token_jti, "user": user_id,
                        "expires": token_expires_at})
                self._audit(db, "password_change", user_id=user_id, outcome="success")
        if denied:
            raise HTTPException(status_code=400, detail="Current password is incorrect")

    def _is_user_admin(self, db, actor_id: UUID) -> bool:
        return db.execute(text("""
            SELECT 1 FROM user_roles ur JOIN roles r USING(role_id)
            WHERE ur.user_id=:actor AND r.payload->>'is_active'='true'
              AND lower(r.payload->>'role_name') IN ('admin','user_admin')
            LIMIT 1
        """), {"actor": actor_id}).scalar_one_or_none() is not None

    def _require_user_admin(self, actor_id: UUID, operation: str) -> None:
        with self.session_factory.begin() as db:
            allowed = self._is_user_admin(db, actor_id)
            if not allowed:
                self._audit(db, "authorization_check", user_id=actor_id,
                            outcome="denied", metadata={"operation": operation})
        if not allowed:
            raise HTTPException(status_code=403, detail="User administrator role required")

    def create_user(self, actor_id: UUID, username: str, password: str,
                    *, allow_upload: bool = False) -> UUID:
        self._require_user_admin(actor_id, "user_creation")
        with self.session_factory.begin() as db:
            user_id = self._insert_user(db, username, password,
                                        role_ids=[], allow_upload=allow_upload)
            self._audit(db, "user_creation", user_id=actor_id, outcome="success",
                        metadata={"target_user_id": str(user_id),
                                  "allow_upload": allow_upload})
        return user_id

    def admin_reset_password(self, actor_id: UUID, target_id: UUID,
                             new_password: str) -> None:
        self._require_user_admin(actor_id, "password_reset")
        password_hash = self._hash_new_password(new_password)
        with self.session_factory.begin() as db:
            updated = db.execute(text("""
                UPDATE custom_credentials SET password_hash=:hash,password_changed_at=now()
                WHERE user_id=:id RETURNING user_id
            """), {"hash": password_hash, "id": target_id}).scalar_one_or_none()
            if updated is not None:
                db.execute(text("UPDATE refresh_tokens SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL"), {"id": target_id})
                self._audit(db, "password_reset", user_id=actor_id, outcome="success",
                            metadata={"target_user_id": str(target_id)})
        if updated is None:
            raise HTTPException(status_code=404, detail="User not found")

    def set_account_active(self, actor_id: UUID, target_id: UUID, active: bool) -> None:
        if actor_id == target_id and not active:
            raise ValueError("You cannot deactivate your own account")
        denial = None
        with self.session_factory.begin() as db:
            is_admin = db.execute(text("""
                SELECT 1 FROM user_roles ur JOIN roles r USING(role_id)
                WHERE ur.user_id=:actor AND r.payload->>'is_active'='true'
                  AND lower(r.payload->>'role_name') IN ('admin','user_admin')
            """), {"actor": actor_id}).scalar_one_or_none()
            if is_admin is None:
                denial = 403
                self._audit(db, "authorization_check", user_id=actor_id,
                            outcome="denied", metadata={"operation": "account_status"})
            else:
                row = db.execute(text("SELECT payload FROM users WHERE user_id=:id FOR UPDATE"), {"id": target_id}).scalar_one_or_none()
                if row is None:
                    denial = 404
                    self._audit(db, "authorization_check", user_id=actor_id,
                                outcome="denied", metadata={"operation": "account_status", "reason": "user_not_found"})
                else:
                    user = User.model_validate(row)
                    db.execute(text("UPDATE users SET payload=CAST(:payload AS JSONB) WHERE user_id=:id"),
                               {"payload": user.model_copy(update={"is_active": active}).model_dump_json(), "id": target_id})
                    if not active:
                        db.execute(text("UPDATE refresh_tokens SET revoked_at=now() WHERE user_id=:id AND revoked_at IS NULL"), {"id": target_id})
                    self._audit(db, "account_activation" if active else "account_deactivation",
                                user_id=actor_id, outcome="success", metadata={"target_user_id": str(target_id)})
        if denial == 403:
            raise HTTPException(status_code=403, detail="User administrator role required")
        if denial == 404:
            raise HTTPException(status_code=404, detail="User not found")

    def set_user_roles(self, actor_id: UUID, target_id: UUID, role_ids: list[UUID]) -> None:
        denial = None
        with self.session_factory.begin() as db:
            is_admin = db.execute(text("""
                SELECT 1 FROM user_roles ur JOIN roles r USING(role_id)
                WHERE ur.user_id=:actor AND r.payload->>'is_active'='true'
                  AND lower(r.payload->>'role_name') IN ('admin','user_admin')
            """), {"actor": actor_id}).scalar_one_or_none()
            if is_admin is None:
                denial = 403
                self._audit(db, "authorization_check", user_id=actor_id,
                            outcome="denied", metadata={"operation": "role_assignment"})
            else:
                row = db.execute(text("SELECT payload FROM users WHERE user_id=:id FOR UPDATE"),
                                 {"id": target_id}).scalar_one_or_none()
                if row is None:
                    denial = 404
                    self._audit(db, "authorization_check", user_id=actor_id,
                                outcome="denied", metadata={"operation": "role_assignment", "reason": "user_not_found"})
                else:
                    unique_ids = list(dict.fromkeys(role_ids))
                    if actor_id == target_id:
                        held = db.execute(text("""
                            SELECT r.role_id FROM user_roles ur JOIN roles r USING(role_id)
                            WHERE ur.user_id=:actor
                              AND lower(r.payload->>'role_name') IN ('admin','user_admin')
                        """), {"actor": actor_id}).scalars().all()
                        if not set(held) <= set(unique_ids):
                            raise ValueError("You cannot remove your own administrator role")
                    for role_id in unique_ids:
                        role = db.execute(text("SELECT 1 FROM roles WHERE role_id=:id AND payload->>'is_active'='true'"),
                                          {"id": role_id}).scalar_one_or_none()
                        if role is None:
                            denial = 400
                            self._audit(db, "authorization_check", user_id=actor_id,
                                        outcome="denied", metadata={"operation": "role_assignment", "reason": "invalid_role"})
                            break
                    if denial is None:
                        user = User.model_validate(row)
                        updated = user.model_copy(update={"role_ids": unique_ids})
                        db.execute(text("UPDATE users SET payload=CAST(:payload AS JSONB) WHERE user_id=:id"),
                                   {"payload": updated.model_dump_json(), "id": target_id})
                        db.execute(text("DELETE FROM user_roles WHERE user_id=:id"), {"id": target_id})
                        if unique_ids:
                            db.execute(text("INSERT INTO user_roles(user_id,role_id) VALUES(:user,:role)"),
                                       [{"user": target_id, "role": role_id} for role_id in unique_ids])
                        self._audit(db, "role_assignment", user_id=actor_id, outcome="success",
                                    metadata={"target_user_id": str(target_id), "role_ids": [str(v) for v in unique_ids]})
        if denial == 403:
            raise HTTPException(status_code=403, detail="User administrator role required")
        if denial == 404:
            raise HTTPException(status_code=404, detail="User not found")
        if denial == 400:
            raise HTTPException(status_code=400, detail="One or more roles are invalid or inactive")


@lru_cache(maxsize=1)
def get_custom_auth() -> CustomAuthService:
    return CustomAuthService()
