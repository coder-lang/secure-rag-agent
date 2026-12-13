"""End-to-end authentication tests against a real, disposable PostgreSQL.

Skipped unless TEST_DATABASE_URL is set. Each run works inside its own new
schema, which is dropped afterwards. Never point this at production.
"""

import os
import secrets
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api import auth as auth_api
from app.authentication import current_user
from app.authentication.custom_auth import CustomAuthService
from app.config import settings
from app.models.permission import PermissionAction, ResourceType
from app.services.authorization_service import AuthorizationService
from app.services.user_resolver import UserResolver

DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not set")

ROOT = Path(__file__).resolve().parent.parent / "database"


def _run_sql(engine, sql):
    connection = engine.raw_connection()
    try:
        connection.cursor().execute(sql)
        connection.commit()
    finally:
        connection.close()


@pytest.fixture
def engine():
    schema = f"auth_test_{uuid4().hex}"
    admin = create_engine(DATABASE_URL)
    with admin.begin() as db:
        db.execute(text(f"CREATE SCHEMA {schema}"))
    scoped = create_engine(DATABASE_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield scoped
    finally:
        scoped.dispose()
        with admin.begin() as db:
            db.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def _initialize(engine):
    _run_sql(engine, (ROOT / "schema.sql").read_text())
    for migration in sorted((ROOT / "migrations").glob("*.sql")):
        _run_sql(engine, migration.read_text())


@pytest.fixture
def env(engine, monkeypatch):
    _initialize(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    service = CustomAuthService(session_factory=sessions)
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "custom")
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", secrets.token_hex(32))
    monkeypatch.setattr(current_user, "get_custom_auth", lambda: service)
    monkeypatch.setattr(auth_api, "get_custom_auth", lambda: service)
    app = FastAPI()
    app.include_router(auth_api.router, prefix="/api/v1")
    password = secrets.token_urlsafe(24)
    assert service.ensure_initial_admin("Root.Admin", password) is True
    return TestClient(app), service, sessions, password


def _login(client, username, password):
    return client.post("/api/v1/auth/login",
                       json={"username": username, "password": password})


def _bearer(response):
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_initial_admin_is_created_once_and_stored_as_argon2id(env):
    client, service, sessions, password = env
    assert service.ensure_initial_admin("second-admin", secrets.token_urlsafe(24)) is False
    assert service.ensure_initial_admin("", "") is False
    with sessions() as db:
        rows = db.execute(text(
            "SELECT username_normalized, password_hash FROM custom_credentials"
        )).all()
    assert [row[0] for row in rows] == ["root.admin"]
    assert rows[0][1].startswith("$argon2id$")
    assert password not in rows[0][1]
    assert _login(client, "ROOT.ADMIN", password).status_code == 200


def test_initial_admin_requires_credentials_and_a_strong_password(engine):
    _initialize(engine)
    service = CustomAuthService(session_factory=sessionmaker(bind=engine))
    with pytest.raises(RuntimeError, match="INITIAL_ADMIN"):
        service.ensure_initial_admin("", "")
    with pytest.raises(ValueError, match="Password must be"):
        service.ensure_initial_admin("admin", "short")


def test_bad_credentials_are_rejected_and_rate_limited(env):
    client, *_ = env
    assert _login(client, "nobody", "wrong-password-value").status_code == 401
    for _ in range(CustomAuthService.MAX_LOGIN_FAILURES - 1):
        assert _login(client, "root.admin", "wrong-password-value").status_code == 401
    assert _login(client, "root.admin", "wrong-password-value").status_code == 429


def test_validation_errors_from_the_application_do_not_echo_passwords():
    from app.main import app

    response = TestClient(app).post("/api/v1/auth/login", json={"password": "do-not-echo-me"})
    assert response.status_code == 422
    assert "do-not-echo-me" not in response.text


def test_token_refresh_password_change_and_logout(env):
    client, _, _, password = env
    first = _login(client, "root.admin", password)
    rotated = client.post("/api/v1/auth/refresh",
                          json={"refresh_token": first.json()["refresh_token"]})
    assert rotated.status_code == 200

    new_password = secrets.token_urlsafe(24)
    changed = client.post("/api/v1/auth/password/change", headers=_bearer(rotated),
                          json={"current_password": password, "new_password": new_password})
    assert changed.status_code == 204
    assert _login(client, "root.admin", password).status_code == 401

    session = _login(client, "root.admin", new_password)
    out = client.post("/api/v1/auth/logout", headers=_bearer(session),
                      json={"refresh_token": session.json()["refresh_token"]})
    assert out.status_code == 204
    assert client.post("/api/v1/auth/logout", headers=_bearer(session),
                       json={}).status_code == 401


def test_admin_manages_users_and_document_permissions_still_apply(env):
    client, _, sessions, password = env
    admin = _bearer(_login(client, "root.admin", password))
    user_password = secrets.token_urlsafe(24)
    body = {"username": "member", "password": user_password}

    created = client.post("/api/v1/auth/admin/users", headers=admin, json=body)
    assert created.status_code == 201
    user_id = created.json()["user_id"]
    with pytest.raises(ValueError, match="already exists"):
        client.post("/api/v1/auth/admin/users", headers=admin, json=body)

    member = _bearer(_login(client, "member", user_password))
    denied = client.post("/api/v1/auth/admin/users", headers=member,
                         json={"username": "other", "password": user_password})
    assert denied.status_code == 403

    authorization = AuthorizationService(sessions)
    resolver = UserResolver(sessions, uuid4())
    resolved = resolver.resolve_internal(user_id)
    assert resolved.username == "member"
    assert not authorization.authorize_action(
        resolved.user_id, PermissionAction.UPLOAD, ResourceType.DOCUMENT, "*")
    with sessions() as db:
        admin_id = db.execute(text(
            "SELECT user_id FROM custom_credentials WHERE username_normalized='root.admin'"
        )).scalar_one()
    assert authorization.authorize_action(
        admin_id, PermissionAction.UPLOAD, ResourceType.DOCUMENT, "*")
    assert authorization.get_authorized_chunk_ids(admin_id) == []

    new_password = secrets.token_urlsafe(24)
    assert client.put(f"/api/v1/auth/admin/users/{user_id}/password", headers=admin,
                      json={"new_password": new_password}).status_code == 204
    assert _login(client, "member", new_password).status_code == 200

    assert client.put(f"/api/v1/auth/admin/users/{user_id}/active", headers=admin,
                      json={"active": False}).status_code == 204
    assert client.post("/api/v1/auth/logout", headers=member, json={}).status_code == 401
    assert _login(client, "member", new_password).status_code == 401


def test_admin_cannot_lock_themselves_out(env):
    client, service, sessions, _ = env
    with sessions() as db:
        admin_id = db.execute(text("SELECT user_id FROM custom_credentials")).scalar_one()
    with pytest.raises(ValueError, match="deactivate your own"):
        service.set_account_active(admin_id, admin_id, False)
    with pytest.raises(ValueError, match="own administrator role"):
        service.set_user_roles(admin_id, admin_id, [])


def test_email_and_registration_routes_are_gone(env):
    client, *_ = env
    for path in ("register", "activate", "password/reset", "password/reset/confirm"):
        assert client.post(f"/api/v1/auth/{path}", json={}).status_code == 404


def test_migration_renames_email_login_without_losing_accounts(engine):
    old_schema = (ROOT / "schema.sql").read_text().replace(
        "username_normalized TEXT", "email_normalized TEXT")
    _run_sql(engine, old_schema)
    user_id = uuid4()
    with engine.begin() as db:
        db.execute(text("INSERT INTO users(user_id,payload) VALUES(:id,'{}')"), {"id": user_id})
        db.execute(text(
            "INSERT INTO custom_credentials(user_id,email_normalized,password_hash) "
            "VALUES(:id,'old@example.com','hash')"), {"id": user_id})
    _initialize(engine)
    _initialize(engine)  # rerunning is harmless
    with engine.connect() as db:
        assert db.execute(text(
            "SELECT username_normalized, password_hash FROM custom_credentials"
        )).one() == ("old@example.com", "hash")
