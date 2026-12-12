from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.authentication.current_user import (
    AuthenticatedUser,
    get_current_user,
)

from app.models.permission import (
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)

router = APIRouter(tags=["Permissions"])


class PermissionRequest(BaseModel):
    principal_type: PrincipalType
    principal_id: str = Field(min_length=1)

    resource_type: ResourceType
    resource_id: str = Field(min_length=1)

    action: PermissionAction
    effect: PermissionEffect

    department: str | None = None
    classification: str | None = None


@router.post("/permissions")
async def manage_permissions(
    payload: PermissionRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
):
    service = request.app.state.runtime_services

    return await run_in_threadpool(
        service.create_permission,
        user.entra_object_id,
        payload.model_dump(),
    )
