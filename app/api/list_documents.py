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
        service.list_authorized, user.entra_object_id
    )

    return {
        "documents": documents
    }
