from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.authentication.current_user import (
    AuthenticatedUser,
    get_current_user,
)

router = APIRouter(tags=["Documents"])


class ChunkText(BaseModel):
    text: str = Field(min_length=1, max_length=10000)


@router.patch("/chunks/{chunk_id}")
async def update_chunk(
    chunk_id: UUID,
    payload: ChunkText,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
):
    service = request.app.state.runtime_services
    return await run_in_threadpool(
        service.update_chunk, user.user_id, chunk_id, payload.text
    )


@router.post("/chunks/{chunk_id}/restore")
async def restore_chunk(
    chunk_id: UUID,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
):
    service = request.app.state.runtime_services
    return await run_in_threadpool(service.restore_chunk, user.user_id, chunk_id)


@router.post("/chunks/{chunk_id}/reindex")
async def reindex_chunk(
    chunk_id: UUID,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
):
    service = request.app.state.runtime_services
    return await run_in_threadpool(service.reindex_chunk, user.user_id, chunk_id)
