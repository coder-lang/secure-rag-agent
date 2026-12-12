from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.authentication.current_user import (
    AuthenticatedUser,
    get_current_user,
)


router = APIRouter(tags=["Chat"])


class QuestionRequest(BaseModel):

    question: str = Field(
        min_length=1,
        max_length=10000
    )

    conversation_id: UUID | None = None

    top_k: int = Field(
        default=5,
        ge=1,
        le=20
    )


@router.post("/ask")
async def ask_question(
    payload: QuestionRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user)
):

    service, db = request.app.state.runtime_services.create_rag_service()
    try:
        return await service.answer(
            user_id=user.entra_object_id,
            question=payload.question,
            conversation_id=payload.conversation_id,
            top_k=payload.top_k,
        )
    finally:
        db.close()
