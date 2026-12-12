from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool

from app.authentication.current_user import (
    AuthenticatedUser,
    get_current_user,
)

router = APIRouter(tags=["Documents"])


@router.delete("/chunks/{chunk_id}", status_code=202)
async def delete_chunk(
    chunk_id: UUID,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
):
    service = request.app.state.runtime_services

    return await run_in_threadpool(
        service.delete_chunk, user.entra_object_id, chunk_id
    )
