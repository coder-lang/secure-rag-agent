from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi import HTTPException, status

from app.authentication.current_user import (
    AuthenticatedUser,
    get_current_user,
)

router = APIRouter(tags=["Documents"])

MAX_PDF_SIZE = 25 * 1024 * 1024


@router.post("/documents", status_code=202)
async def upload_pdf(
    request: Request,
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported",
        )

    content = await file.read(MAX_PDF_SIZE + 1)

    if len(content) > MAX_PDF_SIZE:
        raise HTTPException(
            status_code=413,
            detail="PDF exceeds the upload limit",
        )

    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail="Invalid PDF signature",
        )

    service = request.app.state.document_upload_service

    return await service.upload(
        user_id=user.entra_object_id,
        filename=file.filename,
        content=content,
    )