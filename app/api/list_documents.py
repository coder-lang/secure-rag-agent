from fastapi import APIRouter, Depends, Request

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
    service = request.app.state.document_listing_service

    documents = service.list_authorized(
        user_id=user.entra_object_id,
    )

    return {
        "documents": documents
    }