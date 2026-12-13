from datetime import timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.authentication.custom_auth import get_custom_auth
from app.authentication.current_user import AuthenticatedUser, get_current_user
from app.config import settings

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _require_custom() -> None:
    if settings.AUTH_PROVIDER != "custom":
        raise HTTPException(status_code=404, detail="Not found")


class LoginRequest(BaseModel):
    # Up to 320 characters so accounts carried over from earlier releases still work.
    username: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=12, max_length=128)
    allow_upload: bool = False


class NewPasswordRequest(BaseModel):
    new_password: str = Field(min_length=12, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=256)


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=256)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class ActiveRequest(BaseModel):
    active: bool


class RolesRequest(BaseModel):
    role_ids: list[UUID] = Field(max_length=100)


@router.post("/login")
def login(payload: LoginRequest, request: Request):
    _require_custom()
    client_ip = request.client.host if request.client else "unknown"
    return get_custom_auth().login(payload.username, payload.password, client_ip)


@router.post("/refresh")
def refresh(payload: RefreshRequest):
    _require_custom()
    return get_custom_auth().refresh(payload.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: LogoutRequest, user: AuthenticatedUser = Depends(get_current_user)):
    if user.provider != "custom":
        raise HTTPException(status_code=404, detail="Not found")
    get_custom_auth().logout(
        payload.refresh_token, user.user_id, user.token_jti,
        user.token_expires_at.astimezone(timezone.utc),
    )


@router.post("/password/change", status_code=status.HTTP_204_NO_CONTENT)
def change_password(payload: PasswordChangeRequest,
                    user: AuthenticatedUser = Depends(get_current_user)):
    if user.provider != "custom":
        raise HTTPException(status_code=404, detail="Not found")
    get_custom_auth().change_password(
        user.user_id, payload.current_password, payload.new_password,
        user.token_jti, user.token_expires_at.astimezone(timezone.utc),
    )


@router.post("/admin/users", status_code=status.HTTP_201_CREATED)
def create_user(payload: CreateUserRequest,
                actor: AuthenticatedUser = Depends(get_current_user)):
    _require_custom()
    user_id = get_custom_auth().create_user(
        actor.user_id, payload.username, payload.password,
        allow_upload=payload.allow_upload,
    )
    return {"user_id": str(user_id)}


@router.put("/admin/users/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
def reset_user_password(user_id: UUID, payload: NewPasswordRequest,
                        actor: AuthenticatedUser = Depends(get_current_user)):
    _require_custom()
    get_custom_auth().admin_reset_password(actor.user_id, user_id, payload.new_password)


@router.put("/admin/users/{user_id}/active", status_code=status.HTTP_204_NO_CONTENT)
def set_user_active(user_id: UUID, payload: ActiveRequest,
                    actor: AuthenticatedUser = Depends(get_current_user)):
    get_custom_auth().set_account_active(actor.user_id, user_id, payload.active)


@router.put("/admin/users/{user_id}/roles", status_code=status.HTTP_204_NO_CONTENT)
def set_user_roles(user_id: UUID, payload: RolesRequest,
                   actor: AuthenticatedUser = Depends(get_current_user)):
    get_custom_auth().set_user_roles(actor.user_id, user_id, payload.role_ids)
