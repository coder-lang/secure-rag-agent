from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool

from app.authentication.current_user import (
    AuthenticatedUser,
    get_current_user,
)

router = APIRouter(tags=["Documents"])


@router.get("/documents")
async def list_documents(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
):
    service = request.app.state.runtime_services

    documents = await run_in_threadpool(
        service.list_authorized, user.user_id
    )

    return {
        "documents": documents
    }


@router.get("/documents/{document_id}/chunks")
async def list_chunks(
    document_id: UUID,
    request: Request,
    detail: bool = False,
    include_deleted: bool = False,
    user: AuthenticatedUser = Depends(get_current_user),
):
    service = request.app.state.runtime_services

    chunks = await run_in_threadpool(
        service.list_chunks, user.user_id, document_id, detail, include_deleted
    )

    return {"chunks": chunks}
