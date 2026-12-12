from fastapi import FastAPI

from app.api import (
    upload_pdf,
    update_pdf,
    delete_pdf,
    delete_page,
    delete_chunk,
    list_documents,
    manage_permissions,
    ask_question,
)

from app.config import settings


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Secure RAG Chatbot API",
)


@app.get("/health", tags=["System"])
def health():
    return {
        "status": "running",
        "application": settings.APP_NAME,
    }


app.include_router(
    upload_pdf.router,
    prefix="/api/v1",
)

app.include_router(
    update_pdf.router,
    prefix="/api/v1",
)

app.include_router(
    delete_pdf.router,
    prefix="/api/v1",
)

app.include_router(
    delete_page.router,
    prefix="/api/v1",
)

app.include_router(
    delete_chunk.router,
    prefix="/api/v1",
)

app.include_router(
    list_documents.router,
    prefix="/api/v1",
)

app.include_router(
    manage_permissions.router,
    prefix="/api/v1",
)

app.include_router(
    ask_question.router,
    prefix="/api/v1",
)