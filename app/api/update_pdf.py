from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    UploadFile,
)

from app.authentication.current_user import (
    AuthenticatedUser,
    get_current_user,
)
from app.config import settings

router = APIRouter(tags=["Documents"])

@router.put("/documents/{document_id}")
async def update_pdf(
    document_id: UUID,
    request: Request,
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported",
        )

    content = await file.read(settings.MAX_UPLOAD_BYTES + 1)

    if len(content) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail="PDF exceeds the upload limit",
        )

    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail="Invalid PDF signature",
        )

    service = request.app.state.runtime_services

    return await service.submit_update(
        user_id=user.entra_object_id,
        document_id=document_id,
        filename=file.filename,
        content=content,
    )
