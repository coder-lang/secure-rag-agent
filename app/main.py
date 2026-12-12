from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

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
from app.observability.otel_config import OpenTelemetryConfig


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Validate the complete deployment contract before serving requests.
    settings.validate()
    OpenTelemetryConfig.configure()
    from app.metadata_db.postgres_connection import SessionLocal, engine
    from app.services.authorization_service import AuthorizationService
    from app.services.runtime_services import RuntimeServices
    from app.services.service_container import (
        ServiceContainer,
        ServiceDependencies,
    )
    from app.services.user_resolver import UserResolver
    from app.vector_db.chroma_client import ChromaClient

    if engine is None:
        raise RuntimeError("DATABASE_URL must be configured before database startup")
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
        missing_tables = connection.execute(text("""
            SELECT required.name
            FROM unnest(ARRAY[
                'users', 'roles', 'user_roles', 'documents',
                'document_versions', 'pages', 'chunks', 'indexing_jobs',
                'permissions', 'audit_events', 'conversations',
                'conversation_messages'
            ]) AS required(name)
            WHERE to_regclass('public.' || required.name) IS NULL
        """)).scalars().all()
        if missing_tables:
            raise RuntimeError(
                "Database schema is incomplete; initialize it before startup"
            )

    chroma = ChromaClient()
    if not chroma.check_connection():
        raise RuntimeError("ChromaDB is unavailable")

    user_resolver = UserResolver(
        SessionLocal,
        UUID(settings.ENTRA_TENANT_ID),
    )
    authorization = AuthorizationService(SessionLocal)
    container = ServiceContainer(ServiceDependencies(
        user_resolver=user_resolver,
        authorization_service=authorization,
    ))
    runtime = RuntimeServices(
        container,
        user_resolver,
        authorization,
        container.collection,
        container.embedding_generator,
    )
    _app.state.runtime_services = runtime

    try:
        yield
    finally:
        engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Secure RAG Chatbot API",
    lifespan=lifespan,
)


@app.exception_handler(PermissionError)
async def permission_error_handler(_request, exc: PermissionError):
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(LookupError)
async def lookup_error_handler(_request, exc: LookupError):
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ValueError)
async def value_error_handler(_request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/health", tags=["System"])
def health():
    return {
        "status": "running",
        "application": settings.APP_NAME,
    }


@app.get("/health/live", tags=["System"])
def liveness():
    return {"status": "alive"}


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
