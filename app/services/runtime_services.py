from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text

from app.config import settings
from app.ingestion.content_hasher import ContentHasher
from app.ingestion.page_extractor import PageExtractor
from app.ingestion.pdf_extractor import PDFExtractor
from app.ingestion.text_chunker import TextChunker
from app.ingestion.text_cleaner import TextCleaner
from app.metadata_db.postgres_connection import SessionLocal
from app.models.audit_event import (
    AuditAction,
    AuditEvent,
    AuditOutcome,
    AuditResourceType,
)
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.document_version import DocumentVersion
from app.models.indexing_job import IndexingJob, IndexingStatus
from app.models.page import Page
from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)
from app.storage.local_pdf_storage import LocalPDFStorage
from app.vector_db.vector_deletion import VectorDeletion
from app.vector_db.vector_writer import VectorWriter


class RuntimeServices:
    """Request-facing operations assembled from the project's repositories."""

    def __init__(self, service_container, user_resolver, authorization_service,
                 collection, embedding_generator):
        self.container = service_container
        self.user_resolver = user_resolver
        self.authorization = authorization_service
        self.collection = collection
        self.embedding_generator = embedding_generator
        self.vector_writer = VectorWriter(collection)
        self.vector_deletion = VectorDeletion(collection)
        self.storage = LocalPDFStorage(settings.PDF_STORAGE_PATH)
        self.pdf_extractor = PDFExtractor()
        self.page_extractor = PageExtractor()
        self.text_cleaner = TextCleaner()
        self.chunker = TextChunker(chunk_size=500, chunk_overlap=50)

    def create_rag_service(self):
        service, db = self.container.create_rag_service()
        return service, db

    def _internal_user_id(self, user_id: UUID) -> UUID:
        user = self.user_resolver.resolve_internal(user_id)
        if user is None:
            raise PermissionError("User account is not authorized")
        return user.user_id

    def _check_upload_permission(self, internal_user_id: UUID) -> None:
        self.authorization.require_action(
            internal_user_id,
            PermissionAction.UPLOAD,
            ResourceType.DOCUMENT,
            "*",
        )

    @staticmethod
    def _record_audit(db, actor_id: UUID, action: AuditAction,
                      resource_type: AuditResourceType,
                      resource_id: UUID) -> None:
        event = AuditEvent(
            request_id=uuid4(), actor_user_id=actor_id,
            action=action, resource_type=resource_type,
            resource_id=resource_id, outcome=AuditOutcome.SUCCESS,
        )
        db.execute(text("INSERT INTO audit_events (event_id, request_id, actor_user_id, payload) VALUES (:id, :request_id, :actor, CAST(:payload AS JSONB))"), {
            "id": event.event_id, "request_id": event.request_id,
            "actor": actor_id, "payload": event.model_dump_json(),
        })

    def _prepare_index(self, content: bytes, document_id: UUID,
                       version_id: UUID):
        pdf = self.pdf_extractor.open_pdf(
            content, max_pages=settings.MAX_PDF_PAGES
        )
        try:
            pages = []
            chunks = []
            for page_data in self.page_extractor.extract_pages(pdf):
                cleaned_text = self.text_cleaner.clean(page_data["text"])
                page = Page(
                    document_id=document_id,
                    version_id=version_id,
                    page_number=page_data["page_number"],
                    content_hash=ContentHasher.hash_text(cleaned_text),
                    text=cleaned_text,
                )
                pages.append(page)
                for index, chunk_text in enumerate(self.chunker.split(cleaned_text)):
                    if not chunk_text.strip():
                        continue
                    chunks.append(Chunk(
                        document_id=document_id,
                        version_id=version_id,
                        page_id=page.page_id,
                        chunk_index=index,
                        text=chunk_text,
                        content_hash=ContentHasher.hash_text(chunk_text),
                        embedding_schema_id=(
                            f"{settings.AZURE_OPENAI_API_VERSION}:"
                            f"{settings.AZURE_OPENAI_EMBEDDING_DEPLOYMENT}"
                        ),
                        classification="restricted",
                        classification_status="verified",
                        information_ids=[],
                    ))
            if not any(page.text for page in pages):
                raise ValueError("PDF contains no extractable text")
            return pages, chunks
        finally:
            pdf.close()

    def _index_vectors(self, document_id: UUID, version_id: UUID,
                       pages: list[Page], chunks: list[Chunk]) -> None:
        page_numbers = {page.page_id: page.page_number for page in pages}
        for start in range(0, len(chunks), 64):
            batch = chunks[start:start + 64]
            embeddings = self.embedding_generator.generate(
                [chunk.text for chunk in batch]
            )
            if len(embeddings) != len(batch):
                raise RuntimeError("Embedding service returned an incomplete batch")
            self.vector_writer.upsert_chunks([
                {
                    "chunk_id": chunk.chunk_id,
                    "document_id": document_id,
                    "version_id": version_id,
                    "page_id": chunk.page_id,
                    "page_number": page_numbers[chunk.page_id],
                    "chunk_index": chunk.chunk_index,
                    "text": chunk.text,
                    "embedding": embedding,
                    "embedding_schema_id": chunk.embedding_schema_id,
                    "classification": chunk.classification,
                    # Retrieval requires "active". Visibility is still decided by
                    # PostgreSQL, which authorizes nothing until it commits.
                    "status": "active",
                }
                for chunk, embedding in zip(batch, embeddings)
            ])

    @staticmethod
    def _insert_records(db, document: Document, version: DocumentVersion,
                        pages: list[Page], chunks: list[Chunk],
                        permissions: list[Permission], job: IndexingJob,
                        actor_id: UUID, action: AuditAction) -> None:
        db.execute(text("INSERT INTO documents (document_id, payload) VALUES (:id, CAST(:payload AS JSONB))"), {
            "id": document.document_id, "payload": document.model_dump_json(),
        })
        db.execute(text("INSERT INTO document_versions (version_id, document_id, payload) VALUES (:version_id, :document_id, CAST(:payload AS JSONB))"), {
            "version_id": version.version_id, "document_id": document.document_id,
            "payload": version.model_dump_json(),
        })
        if pages:
            db.execute(text("INSERT INTO pages (page_id, document_id, version_id, payload) VALUES (:page_id, :document_id, :version_id, CAST(:payload AS JSONB))"), [
                {"page_id": p.page_id, "document_id": p.document_id,
                 "version_id": p.version_id, "payload": p.model_dump_json()} for p in pages
            ])
        if chunks:
            db.execute(text("INSERT INTO chunks (chunk_id, document_id, version_id, page_id, payload) VALUES (:chunk_id, :document_id, :version_id, :page_id, CAST(:payload AS JSONB))"), [
                {"chunk_id": c.chunk_id, "document_id": c.document_id,
                 "version_id": c.version_id, "page_id": c.page_id,
                 "payload": c.model_dump_json()} for c in chunks
            ])
        db.execute(text("INSERT INTO indexing_jobs (job_id, document_id, version_id, payload) VALUES (:job_id, :document_id, :version_id, CAST(:payload AS JSONB))"), {
            "job_id": job.job_id, "document_id": job.document_id,
            "version_id": job.version_id, "payload": job.model_dump_json(),
        })
        for permission in permissions:
            db.execute(text("INSERT INTO permissions (permission_id, principal_type, principal_id, payload) VALUES (:id, :type, :principal, CAST(:payload AS JSONB))"), {
                "id": permission.permission_id,
                "type": permission.principal_type.value,
                "principal": permission.principal_id,
                "payload": permission.model_dump_json(),
            })
        RuntimeServices._record_audit(
            db, actor_id, action, AuditResourceType.DOCUMENT,
            document.document_id,
        )

    @staticmethod
    def _owner_permissions(user_id: UUID, document_id: UUID) -> list[Permission]:
        return [Permission(
            principal_type=PrincipalType.USER, principal_id=str(user_id),
            resource_type=ResourceType.DOCUMENT, resource_id=str(document_id),
            action=action, effect=PermissionEffect.ALLOW,
        ) for action in (
            PermissionAction.READ, PermissionAction.UPDATE,
            PermissionAction.DELETE, PermissionAction.MANAGE_PERMISSIONS,
        )]

    async def upload(self, user_id: UUID, filename: str, content: bytes) -> dict:
        return await run_in_threadpool(self._upload, user_id, filename, content)

    def _upload(self, entra_id: UUID, filename: str, content: bytes) -> dict:
        owner_id = self._internal_user_id(entra_id)
        self._check_upload_permission(owner_id)
        clean_name = Path(filename).name.strip()[:255]
        if not clean_name:
            raise ValueError("Filename is invalid")
        document_id, version_id = uuid4(), uuid4()
        file_hash = ContentHasher.hash_bytes(content)
        pages, chunks = self._prepare_index(content, document_id, version_id)
        storage_path = self.storage.upload_pdf(document_id, version_id, content)
        try:
            self._index_vectors(document_id, version_id, pages, chunks)
            document = Document(
                document_id=document_id, filename=clean_name,
                file_hash=file_hash, status="active",
            )
            version = DocumentVersion(
                document_id=document_id, version_id=version_id,
                version_number=1, file_hash=file_hash,
                storage_path=storage_path, status="active",
            )
            job = IndexingJob(
                document_id=document_id, version_id=version_id,
                status=IndexingStatus.COMPLETED,
                total_pages=len(pages), processed_pages=len(pages),
                total_chunks=len(chunks), indexed_chunks=len(chunks),
            )
            db = SessionLocal()
            try:
                with db.begin():
                    self._insert_records(
                        db, document, version, pages, chunks,
                        self._owner_permissions(owner_id, document_id),
                        job, owner_id, AuditAction.DOCUMENT_UPLOAD,
                    )
            finally:
                db.close()
        except Exception:
            try:
                self.vector_deletion.delete_document(document_id)
            finally:
                self.storage.delete_pdf(document_id, version_id)
            raise
        return {"document_id": str(document_id), "version_id": str(version_id),
                "status": "indexed", "pages": len(pages), "chunks": len(chunks)}

    async def submit_update(self, user_id: UUID, document_id: UUID,
                            filename: str, content: bytes) -> dict:
        return await run_in_threadpool(
            self._update, user_id, document_id, filename, content
        )

    def _update(self, entra_id: UUID, document_id: UUID,
                filename: str, content: bytes) -> dict:
        owner_id = self._internal_user_id(entra_id)
        self.authorization.require_action(
            owner_id, PermissionAction.UPDATE,
            ResourceType.DOCUMENT, str(document_id),
            classification="restricted",
        )
        db = SessionLocal()
        try:
            row = db.execute(text("SELECT payload FROM documents WHERE document_id=:id"), {"id": document_id}).scalar_one_or_none()
            if row is None or row.get("status") != "active":
                raise LookupError("Document not found")
            count = db.execute(text("SELECT count(*) FROM document_versions WHERE document_id=:id"), {"id": document_id}).scalar_one()
            db.commit()
            clean_name = Path(filename).name.strip()[:255]
            if not clean_name:
                raise ValueError("Filename is invalid")
            version_id = uuid4()
            file_hash = ContentHasher.hash_bytes(content)
            pages, chunks = self._prepare_index(content, document_id, version_id)
            storage_path = self.storage.upload_pdf(document_id, version_id, content)
            try:
                self._index_vectors(document_id, version_id, pages, chunks)
                version = DocumentVersion(
                    document_id=document_id, version_id=version_id,
                    version_number=count + 1, file_hash=file_hash,
                    storage_path=storage_path, status="active",
                )
                updated_document = Document.model_validate(row)
                updated_document = updated_document.model_copy(update={
                    "filename": clean_name, "file_hash": file_hash,
                    "status": "active",
                })
                job = IndexingJob(
                    document_id=document_id, version_id=version_id,
                    status=IndexingStatus.COMPLETED,
                    total_pages=len(pages), processed_pages=len(pages),
                    total_chunks=len(chunks), indexed_chunks=len(chunks),
                )
                with db.begin():
                    db.execute(text("UPDATE document_versions SET payload=jsonb_set(payload, '{status}', '\"superseded\"'::jsonb) WHERE document_id=:id AND payload->>'status'='active'"), {"id": document_id})
                    db.execute(text("UPDATE documents SET payload=CAST(:payload AS JSONB) WHERE document_id=:id"), {"payload": updated_document.model_dump_json(), "id": document_id})
                    db.execute(text("INSERT INTO document_versions (version_id, document_id, payload) VALUES (:version_id, :document_id, CAST(:payload AS JSONB))"), {"version_id": version_id, "document_id": document_id, "payload": version.model_dump_json()})
                    if pages:
                        db.execute(text("INSERT INTO pages (page_id, document_id, version_id, payload) VALUES (:page_id, :document_id, :version_id, CAST(:payload AS JSONB))"), [{"page_id": p.page_id, "document_id": document_id, "version_id": version_id, "payload": p.model_dump_json()} for p in pages])
                    if chunks:
                        db.execute(text("INSERT INTO chunks (chunk_id, document_id, version_id, page_id, payload) VALUES (:chunk_id, :document_id, :version_id, :page_id, CAST(:payload AS JSONB))"), [{"chunk_id": c.chunk_id, "document_id": document_id, "version_id": version_id, "page_id": c.page_id, "payload": c.model_dump_json()} for c in chunks])
                    db.execute(text("INSERT INTO indexing_jobs (job_id, document_id, version_id, payload) VALUES (:job_id, :document_id, :version_id, CAST(:payload AS JSONB))"), {"job_id": job.job_id, "document_id": document_id, "version_id": version_id, "payload": job.model_dump_json()})
                    self._record_audit(
                        db, owner_id, AuditAction.DOCUMENT_UPDATE,
                        AuditResourceType.DOCUMENT, document_id,
                    )
            except Exception:
                try:
                    self.vector_deletion.delete_version(version_id)
                finally:
                    self.storage.delete_pdf(document_id, version_id)
                raise
        finally:
            db.close()
        return {"document_id": str(document_id), "version_id": str(version_id),
                "status": "updated", "pages": len(pages), "chunks": len(chunks)}

    def list_authorized(self, user_id: UUID) -> list[dict]:
        internal_id = self._internal_user_id(user_id)
        with SessionLocal() as db:
            rows = db.execute(text("SELECT payload FROM documents ORDER BY document_id")).scalars().all()
        result = []
        for payload in rows:
            try:
                document_id = UUID(str(payload["document_id"]))
                if payload.get("status") == "active" and self.authorization.can_read_document(internal_id, document_id):
                    result.append(payload)
            except (KeyError, TypeError, ValueError):
                continue
        return result

    def delete(self, user_id: UUID, document_id: UUID) -> dict:
        internal_id = self._internal_user_id(user_id)
        self.authorization.require_action(
            internal_id, PermissionAction.DELETE, ResourceType.DOCUMENT,
            str(document_id), classification="restricted",
        )
        with SessionLocal() as db, db.begin():
            result = db.execute(text("UPDATE documents SET payload=jsonb_set(payload, '{status}', '\"deleted\"'::jsonb) WHERE document_id=:id AND payload->>'status'='active'"), {"id": document_id})
            if not result.rowcount:
                raise LookupError("Document not found")
            db.execute(text("UPDATE document_versions SET payload=jsonb_set(payload, '{status}', '\"deleted\"'::jsonb) WHERE document_id=:id"), {"id": document_id})
            db.execute(text("UPDATE pages SET payload=jsonb_set(payload, '{status}', '\"deleted\"'::jsonb) WHERE document_id=:id"), {"id": document_id})
            db.execute(text("UPDATE chunks SET payload=jsonb_set(payload, '{status}', '\"deleted\"'::jsonb) WHERE document_id=:id"), {"id": document_id})
            self._record_audit(
                db, internal_id, AuditAction.DOCUMENT_DELETE,
                AuditResourceType.DOCUMENT, document_id,
            )
        self.vector_deletion.delete_document(document_id)
        return {"document_id": str(document_id), "status": "deleted"}

    def delete_page(self, user_id: UUID, page_id: UUID) -> dict:
        internal_id = self._internal_user_id(user_id)
        with SessionLocal() as db:
            row = db.execute(text("SELECT document_id FROM pages WHERE page_id=:id"), {"id": page_id}).scalar_one_or_none()
        if row is None:
            raise LookupError("Page not found")
        self.authorization.require_action(
            internal_id, PermissionAction.DELETE, ResourceType.DOCUMENT,
            str(row), classification="restricted",
        )
        if self.authorization.has_explicit_deny(
            internal_id, PermissionAction.DELETE, ResourceType.PAGE,
            str(page_id), classification="restricted",
        ):
            raise PermissionError("Page deletion is not authorized")
        with SessionLocal() as db, db.begin():
            db.execute(text("UPDATE pages SET payload=jsonb_set(payload, '{status}', '\"deleted\"'::jsonb) WHERE page_id=:id"), {"id": page_id})
            db.execute(text("UPDATE chunks SET payload=jsonb_set(payload, '{status}', '\"deleted\"'::jsonb) WHERE page_id=:id"), {"id": page_id})
            self._record_audit(
                db, internal_id, AuditAction.PAGE_DELETE,
                AuditResourceType.PAGE, page_id,
            )
        self.vector_deletion.delete_page(page_id)
        return {"page_id": str(page_id), "status": "deleted"}

    def delete_chunk(self, user_id: UUID, chunk_id: UUID) -> dict:
        internal_id = self._internal_user_id(user_id)
        with SessionLocal() as db:
            row = db.execute(text("SELECT document_id FROM chunks WHERE chunk_id=:id"), {"id": chunk_id}).scalar_one_or_none()
        if row is None:
            raise LookupError("Chunk not found")
        self.authorization.require_action(
            internal_id, PermissionAction.DELETE, ResourceType.DOCUMENT,
            str(row), classification="restricted",
        )
        if self.authorization.has_explicit_deny(
            internal_id, PermissionAction.DELETE, ResourceType.CHUNK,
            str(chunk_id), classification="restricted",
        ):
            raise PermissionError("Chunk deletion is not authorized")
        with SessionLocal() as db, db.begin():
            result = db.execute(text("UPDATE chunks SET payload=jsonb_set(payload, '{status}', '\"deleted\"'::jsonb) WHERE chunk_id=:id"), {"id": chunk_id})
            if not result.rowcount:
                raise LookupError("Chunk not found")
            self._record_audit(
                db, internal_id, AuditAction.CHUNK_DELETE,
                AuditResourceType.CHUNK, chunk_id,
            )
        self.vector_deletion.delete_chunk(chunk_id)
        return {"chunk_id": str(chunk_id), "status": "deleted"}

    def create_permission(self, actor_id: UUID, permission_data: dict) -> dict:
        internal_id = self._internal_user_id(actor_id)
        resource_type = ResourceType(permission_data["resource_type"])
        resource_id = str(permission_data["resource_id"])
        if resource_type == ResourceType.INFORMATION:
            raise ValueError(
                "Information-level permission management requires a classified information catalog"
            )
        try:
            principal_type = PrincipalType(permission_data["principal_type"])
            principal_uuid = UUID(permission_data["principal_id"])
        except (ValueError, TypeError) as exc:
            raise ValueError("principal_id must be a valid UUID") from exc
        table = "users" if principal_type == PrincipalType.USER else "roles"
        id_column = "user_id" if principal_type == PrincipalType.USER else "role_id"
        with SessionLocal() as db:
            principal_exists = db.execute(
                text(f"SELECT 1 FROM {table} WHERE {id_column}=:id"),
                {"id": principal_uuid},
            ).scalar_one_or_none()
            if principal_exists is None:
                raise LookupError("Permission principal not found")

            if resource_type == ResourceType.DOCUMENT:
                parent_document_id = db.execute(
                    text("SELECT document_id FROM documents WHERE document_id=:id"),
                    {"id": resource_id},
                ).scalar_one_or_none()
            else:
                relation = "pages" if resource_type == ResourceType.PAGE else "chunks"
                key = "page_id" if resource_type == ResourceType.PAGE else "chunk_id"
                parent_document_id = db.execute(
                    text(f"SELECT document_id FROM {relation} WHERE {key}=:id"),
                    {"id": resource_id},
                ).scalar_one_or_none()
            if parent_document_id is None:
                raise LookupError("Permission resource not found")
        self.authorization.require_action(
            internal_id,
            PermissionAction.MANAGE_PERMISSIONS,
            ResourceType.DOCUMENT,
            str(parent_document_id),
            classification="restricted",
        )
        if resource_type in {ResourceType.PAGE, ResourceType.CHUNK} and self.authorization.has_explicit_deny(
            internal_id,
            PermissionAction.MANAGE_PERMISSIONS,
            resource_type,
            resource_id,
            classification="restricted",
        ):
            raise PermissionError("Permission management is not authorized")

        with SessionLocal.begin() as db:
            exists = db.execute(text(f"SELECT 1 FROM {table} WHERE {id_column}=:id"), {"id": principal_uuid}).scalar_one_or_none()
            if exists is None:
                raise LookupError("Permission principal not found")
            if resource_type == ResourceType.DOCUMENT:
                relation, key = "documents", "document_id"
            else:
                relation = "pages" if resource_type == ResourceType.PAGE else "chunks"
                key = "page_id" if resource_type == ResourceType.PAGE else "chunk_id"
            resource_exists = db.execute(
                text(f"SELECT 1 FROM {relation} WHERE {key}=:id"),
                {"id": resource_id},
            ).scalar_one_or_none()
            if resource_exists is None:
                raise LookupError("Permission resource not found")
            permission = Permission.model_validate(permission_data)
            db.execute(text("INSERT INTO permissions (permission_id, principal_type, principal_id, payload) VALUES (:id, :type, :principal, CAST(:payload AS JSONB))"), {
                "id": permission.permission_id,
                "type": permission.principal_type.value,
                "principal": permission.principal_id,
                "payload": permission.model_dump_json(),
            })
            self._record_audit(
                db, internal_id, AuditAction.PERMISSION_CREATE,
                AuditResourceType.PERMISSION, permission.permission_id,
            )
        return permission.model_dump(mode="json")
