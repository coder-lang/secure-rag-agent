from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.authentication import current_user
from app.authentication.custom_auth import CustomAuthService
from app.authentication.token_validator import TokenValidator
from app.models.user import User


SECRET = "test-only-secret-with-enough-diverse-characters-123456789"


def _token(*, secret=SECRET, issuer=CustomAuthService.ISSUER,
           audience=CustomAuthService.AUDIENCE,
           user_id=None,
           expires=datetime.now(timezone.utc) + timedelta(minutes=5),
           token_use="access", token_type=CustomAuthService.ACCESS_TOKEN_TYPE):
    user_id = user_id or uuid4()
    token = jwt.encode({
        "iss": issuer, "aud": audience, "sub": str(user_id),
        "iat": datetime.now(timezone.utc), "exp": expires,
        "jti": str(uuid4()), "token_use": token_use,
    }, secret, algorithm="HS256", headers={"typ": token_type})
    return token, user_id


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalar_one(self):
        return self.value

    def mappings(self):
        return self

    def one_or_none(self):
        return self.value


class _DB:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, *_args, **_kwargs):
        return _Result(self.payload)


class _RefreshDB:
    def __init__(self, row):
        self.row = row
        self.statements = []
        self.new_token_id = uuid4()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement, params=None):
        sql = str(statement)
        self.statements.append((sql, params or {}))
        if "SELECT r.*,u.payload" in sql:
            return _Result(self.row)
        if "SELECT token_id FROM refresh_tokens" in sql:
            return _Result(self.new_token_id)
        return _Result(None)


class _RefreshFactory:
    def __init__(self, db):
        self.db = db

    def begin(self):
        return self.db


def _active_payload(user_id):
    return User(user_id=user_id, username="member", email=None).model_dump(mode="json")


def test_custom_access_token_validates_claims_signature_and_active_identity(monkeypatch):
    user_id = uuid4()
    service = CustomAuthService(session_factory=lambda: _DB(_active_payload(user_id)))
    monkeypatch.setattr("app.authentication.custom_auth.settings.JWT_SECRET_KEY", SECRET)
    token, token_user = _token(user_id=user_id)

    user, jti = service.authenticate_access_token(token)

    assert token_user == user_id
    assert user.user_id == user_id
    assert isinstance(jti, UUID)


@pytest.mark.parametrize("kwargs", [
    {"secret": "another-secret-key-with-different-entropy-987654321"},
    {"issuer": "https://login.microsoftonline.com/tenant/v2.0"},
    {"audience": "another-api"},
    {"expires": datetime.now(timezone.utc) - timedelta(seconds=1)},
    {"token_use": "refresh"},
    {"token_type": "JWT"},
])
def test_custom_access_token_rejects_invalid_expired_or_cross_provider_tokens(monkeypatch, kwargs):
    service = CustomAuthService(session_factory=lambda: _DB(_active_payload(uuid4())))
    monkeypatch.setattr("app.authentication.custom_auth.settings.JWT_SECRET_KEY", SECRET)
    token, _ = _token(**kwargs)

    with pytest.raises(ValueError):
        service.authenticate_access_token(token)


def test_custom_access_token_rejects_revoked_or_unmapped_identity(monkeypatch):
    service = CustomAuthService(session_factory=lambda: _DB(None))
    monkeypatch.setattr("app.authentication.custom_auth.settings.JWT_SECRET_KEY", SECRET)
    token, _ = _token()

    with pytest.raises(ValueError, match="Inactive or revoked"):
        service.authenticate_access_token(token)


def test_entra_rs256_token_cannot_be_accepted_as_custom(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    entra_token = jwt.encode({
        "iss": "https://login.microsoftonline.com/tenant/v2.0",
        "aud": CustomAuthService.AUDIENCE,
        "sub": str(uuid4()), "iat": now,
        "exp": now + timedelta(minutes=5), "jti": str(uuid4()),
        "token_use": "access",
    }, key, algorithm="RS256", headers={"typ": CustomAuthService.ACCESS_TOKEN_TYPE})
    service = CustomAuthService(session_factory=lambda: _DB(None))
    monkeypatch.setattr("app.authentication.custom_auth.settings.JWT_SECRET_KEY", SECRET)

    with pytest.raises(ValueError):
        service.authenticate_access_token(entra_token)


def test_entra_validator_checks_signature_tenant_issuer_audience_and_expiry(monkeypatch):
    tenant = uuid4()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    validator = TokenValidator(str(tenant), "api://rag-api")
    class _SigningKey:
        pass
    signing_key = _SigningKey()
    signing_key.key = key.public_key()
    class _Jwks:
        def get_signing_key_from_jwt(self, _token):
            return signing_key
    validator.jwks_client = _Jwks()

    custom_token, _ = _token()
    with pytest.raises(ValueError):
        validator.validate(custom_token)

    def make_entra_token(*, signing_key=key, token_tenant=tenant,
                         issuer=None, audience="api://rag-api", exp=None):
        now = datetime.now(timezone.utc)
        return jwt.encode({
            "iss": issuer or f"https://login.microsoftonline.com/{tenant}/v2.0",
            "aud": audience, "tid": str(token_tenant), "oid": str(uuid4()),
            "ver": "2.0", "scp": "access_as_user", "iat": now,
            "exp": exp or now + timedelta(minutes=5),
        }, signing_key, algorithm="RS256")

    claims = validator.validate(make_entra_token())
    assert claims["tid"] == str(tenant)
    assert claims["scp"] == "access_as_user"

    for bad in (
        make_entra_token(token_tenant=uuid4()),
        make_entra_token(issuer="https://invalid.example/tenant/v2.0"),
        make_entra_token(audience="api://other-api"),
        make_entra_token(exp=datetime.now(timezone.utc) - timedelta(minutes=2)),
        make_entra_token(signing_key=rsa.generate_private_key(public_exponent=65537, key_size=2048)),
    ):
        with pytest.raises(ValueError):
            validator.validate(bad)


def test_refresh_rotates_token_and_stores_only_hashes(monkeypatch):
    user_id, token_id = uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    row = {
        "token_id": token_id, "user_id": user_id, "token_hash": "a" * 64,
        "expires_at": now + timedelta(days=1), "revoked_at": None,
        "payload": _active_payload(user_id),
    }
    db = _RefreshDB(row)
    service = CustomAuthService(session_factory=_RefreshFactory(db))
    monkeypatch.setattr("app.authentication.custom_auth.settings.JWT_SECRET_KEY", SECRET)

    result = service.refresh("opaque-original-refresh-token")

    assert result["refresh_token"] != "opaque-original-refresh-token"
    assert any("replaced_by=:next" in sql for sql, _ in db.statements)
    inserted = [params for sql, params in db.statements if "INSERT INTO refresh_tokens" in sql]
    assert len(inserted) == 1
    assert inserted[0]["hash"] == service._digest(result["refresh_token"])
    assert result["refresh_token"] not in str(inserted[0])


def test_reused_refresh_token_revokes_sessions_and_is_rejected():
    user_id = uuid4()
    row = {
        "token_id": uuid4(), "user_id": user_id, "token_hash": "b" * 64,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        "revoked_at": datetime.now(timezone.utc), "payload": _active_payload(user_id),
    }
    db = _RefreshDB(row)
    service = CustomAuthService(session_factory=_RefreshFactory(db))

    with pytest.raises(HTTPException, match="reuse detected"):
        service.refresh("replayed-refresh-token")

    assert any("WHERE user_id=:user" in sql for sql, _ in db.statements)
    assert any("INSERT INTO audit_events" in sql for sql, _ in db.statements)


def test_provider_switch_returns_the_same_internal_user_id(monkeypatch):
    user_id = uuid4()
    user = User(user_id=user_id, username="member", email=None)

    class _Custom:
        ISSUER = CustomAuthService.ISSUER
        AUDIENCE = CustomAuthService.AUDIENCE

        def authenticate_access_token(self, _token):
            return user, uuid4()

        def record_auth_event(self, *_args, **_kwargs):
            pass

    monkeypatch.setattr(current_user, "get_custom_auth", lambda: _Custom())
    monkeypatch.setattr(current_user.settings, "AUTH_PROVIDER", "custom")
    monkeypatch.setattr(current_user.jwt, "decode", lambda *_args, **_kwargs: {
        "exp": (datetime.now(timezone.utc) + timedelta(minutes=3)).timestamp()
    })
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="custom-token")
    assert current_user.get_current_user(creds).user_id == user_id

    class _Entra:
        def authenticate(self, _token):
            return {"oid": str(uuid4()), "tid": str(uuid4()), "scp": "access_as_user",
                    "exp": (datetime.now(timezone.utc) + timedelta(minutes=3)).timestamp()}

    monkeypatch.setattr(current_user.settings, "AUTH_PROVIDER", "entra")
    monkeypatch.setattr(current_user, "get_entra_auth", lambda: _Entra())
    monkeypatch.setattr(current_user, "UserResolver", lambda *_args: type(
        "Resolver", (), {"resolve_entra": lambda self, *_ids: user}
    )())
    assert current_user.get_current_user(creds).user_id == user_id


def test_provider_failure_never_retries_the_other_provider(monkeypatch):
    class _Custom:
        def authenticate_access_token(self, _token):
            raise ValueError("bad custom token")

        def record_auth_event(self, *_args, **_kwargs):
            pass

    monkeypatch.setattr(current_user, "get_custom_auth", lambda: _Custom())
    monkeypatch.setattr(current_user.settings, "AUTH_PROVIDER", "custom")
    entra_calls = []
    monkeypatch.setattr(current_user, "get_entra_auth", lambda: entra_calls.append(True))
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="invalid")

    with pytest.raises(HTTPException) as exc:
        current_user.get_current_user(creds)
    assert exc.value.status_code == 401
    assert entra_calls == []


def test_entra_failure_never_retries_custom_auth(monkeypatch):
    class _Custom:
        def __init__(self):
            self.auth_calls = 0

        def authenticate_access_token(self, _token):
            self.auth_calls += 1
            raise AssertionError("custom auth must not be called")

        def record_auth_event(self, *_args, **_kwargs):
            pass

    custom = _Custom()
    class _Entra:
        def authenticate(self, _token):
            raise ValueError("expired Entra token")

    monkeypatch.setattr(current_user, "get_custom_auth", lambda: custom)
    monkeypatch.setattr(current_user.settings, "AUTH_PROVIDER", "entra")
    monkeypatch.setattr(current_user, "get_entra_auth", lambda: _Entra())
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="expired")

    with pytest.raises(HTTPException) as exc:
        current_user.get_current_user(creds)
    assert exc.value.status_code == 401
    assert custom.auth_calls == 0


def test_custom_provider_can_start_without_entra_configuration(monkeypatch):
    from app.config import settings

    configured = {
        "AUTH_PROVIDER": "custom", "DATABASE_URL": "postgresql+psycopg://u:p@db/app",
        "AZURE_OPENAI_API_KEY": "key", "AZURE_OPENAI_ENDPOINT": "https://resource.example.com/",
        "AZURE_OPENAI_API_VERSION": "2024-10-21", "AZURE_OPENAI_DEPLOYMENT": "chat",
        "AZURE_OPENAI_EMBEDDING_DEPLOYMENT": "embed", "ENTRA_TENANT_ID": None,
        "ENTRA_API_AUDIENCE": None, "JWT_SECRET_KEY": SECRET,
        "JWT_ALGORITHM": "HS256",
    }
    for name, value in configured.items():
        monkeypatch.setattr(settings, name, value)

    settings.validate()


def test_custom_auth_routes_are_unavailable_when_entra_is_selected(monkeypatch):
    from app.api.auth import _require_custom

    monkeypatch.setattr("app.api.auth.settings.AUTH_PROVIDER", "entra")
    with pytest.raises(HTTPException) as exc:
        _require_custom()
    assert exc.value.status_code == 404
