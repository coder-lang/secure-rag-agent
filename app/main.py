import asyncio
import logging
import os
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import (
    upload_pdf,
    update_pdf,
    delete_pdf,
    delete_page,
    delete_chunk,
    manage_chunks,
    list_documents,
    manage_permissions,
    ask_question,
    auth as auth_api,
)

from app.config import settings
from app.observability.otel_config import OpenTelemetryConfig


logger = logging.getLogger("uvicorn.error")


async def _sync_pdfs_forever(runtime) -> None:
    """Keep the index in step with the PDF folder, without restarts.

    Polls rather than using inotify, which does not reliably report changes
    made on the host to a Docker bind mount.
    """
    from sqlalchemy import text as sql

    from app.metadata_db.postgres_connection import SessionLocal

    interval = float(os.getenv("PDF_SYNC_INTERVAL_SECONDS", "15"))
    delete_missing = os.getenv("PDF_SYNC_DELETE_MISSING", "true").lower() == "true"

    def owner() -> UUID | None:
        with SessionLocal() as db:
            return db.execute(sql(
                "SELECT user_id FROM custom_credentials "
                "WHERE username_normalized = :n"
            ), {"n": (settings.INITIAL_ADMIN_USERNAME or "").strip().casefold()}
            ).scalar_one_or_none()

    last = None
    while True:
        try:
            owner_id = await run_in_threadpool(owner)
            if owner_id is None:
                logger.warning("PDF sync idle: no initial admin account")
            else:
                result = await run_in_threadpool(
                    lambda: runtime.sync_pdfs(owner_id, delete_missing=delete_missing)
                )
                # Log only when something happened.
                if result != last and any(
                    result.get(k) for k in ("indexed", "updated", "deleted",
                                            "failed", "orphans_removed", "repaired")
                ):
                    logger.info("PDF sync: %s", result)
                last = result
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("PDF sync pass failed: %s", type(exc).__name__)
        await asyncio.sleep(interval)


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
                'conversation_messages', 'auth_identities',
                'custom_credentials', 'refresh_tokens',
                'revoked_access_tokens', 'auth_login_attempts'
            ]) AS required(name)
            WHERE to_regclass('public.' || required.name) IS NULL
        """)).scalars().all()
        if missing_tables:
            raise RuntimeError(
                "Database schema is incomplete; initialize it before startup"
            )
        if connection.execute(text("""
            SELECT 1 FROM information_schema.columns
            WHERE table_schema='public' AND table_name='custom_credentials'
              AND column_name='username_normalized'
        """)).scalar_one_or_none() is None:
            raise RuntimeError("Database migrations are pending; initialize before startup")

    if settings.AUTH_PROVIDER == "custom":
        from app.authentication.custom_auth import get_custom_auth

        get_custom_auth().ensure_initial_admin(
            settings.INITIAL_ADMIN_USERNAME, settings.INITIAL_ADMIN_PASSWORD
        )

    chroma = ChromaClient()
    if not chroma.check_connection():
        raise RuntimeError("ChromaDB is unavailable")

    user_resolver = UserResolver(
        SessionLocal,
        UUID(settings.ENTRA_TENANT_ID)
        if settings.AUTH_PROVIDER == "entra" and settings.ENTRA_TENANT_ID
        else UUID(int=0),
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

    if not os.access(settings.PDF_STORAGE_PATH, os.W_OK | os.X_OK):
        # Uploads fail with 403 until the folder is writable by the API user.
        logger.error(
            "PDF storage path is not writable by this process (uid %s); "
            "see ARCHITECTURE.md, 'Rebuilding from scratch'", os.getuid(),
        )
    elif os.getenv("AUTO_INGEST_PDFS", "true").lower() == "true":
        _app.state.sync_task = asyncio.create_task(_sync_pdfs_forever(runtime))

    try:
        yield
    finally:
        task = getattr(_app.state, "sync_task", None)
        if task:
            task.cancel()
        engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Secure RAG Chatbot API",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request, exc: RequestValidationError):
    # Omit the submitted values so passwords and tokens are never echoed back.
    errors = [
        {"type": error["type"], "loc": error["loc"], "msg": error["msg"]}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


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
    manage_chunks.router,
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

app.include_router(auth_api.router, prefix="/api/v1")
