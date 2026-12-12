from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.authentication.current_user import (
    AuthenticatedUser,
    get_current_user,
)

router = APIRouter(tags=["Documents"])


@router.delete("/pages/{page_id}", status_code=202)
async def delete_page(
    page_id: UUID,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
):
    service = request.app.state.page_deletion_service

    return service.delete(
        user_id=user.entra_object_id,
        page_id=page_id,
    )
