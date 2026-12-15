from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import text

from app.config import settings
from app.ingestion.content_hasher import ContentHasher
from app.ingestion.page_extractor import PageExtractor
from app.ingestion.pdf_extractor import PDFExtractor
from app.indexing.chunk_comparator import ChunkComparator
from app.ingestion.text_chunker import TextChunker
from app.observability.request_tracer import RequestTracer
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
        # Serializes everything that writes vectors before PostgreSQL commits,
        # so reconciliation never mistakes an in-flight upload for orphans.
        self._index_lock = threading.RLock()
        self._tracer = RequestTracer()
        self._hash_cache: dict = {}
        self._missing: dict = {}
        self._failures: dict = {}
        self._scans = 0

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
                       pages: list[Page], chunks: list[Chunk],
                       reuse: dict | None = None) -> tuple[int, int]:
        """Write vectors; chunks in `reuse` (chunk_id -> embedding) are not
        embedded again. Returns (reused, embedded)."""
        reuse = reuse or {}
        page_numbers = {page.page_id: page.page_number for page in pages}
        reused = embedded = 0
        for start in range(0, len(chunks), 64):
            batch = chunks[start:start + 64]
            todo = [c for c in batch if c.chunk_id not in reuse]
            fresh = iter(self.embedding_generator.generate(
                [chunk.text for chunk in todo]
            ) if todo else [])
            embeddings = []
            for chunk in batch:
                if chunk.chunk_id in reuse:
                    embeddings.append(reuse[chunk.chunk_id])
                    reused += 1
                else:
                    try:
                        embeddings.append(next(fresh))
                    except StopIteration:
                        raise RuntimeError(
                            "Embedding service returned an incomplete batch"
                        ) from None
                    embedded += 1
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
        return reused, embedded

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

    def _upload(self, entra_id: UUID, filename: str, content: bytes,
                source: str = "upload") -> dict:
        owner_id = self._internal_user_id(entra_id)
        self._check_upload_permission(owner_id)
        with self._index_lock:
            # The same bytes are never indexed twice for a user who can
            # already read them.
            for payload in self._documents_with_hash(
                ContentHasher.hash_bytes(content)
            ):
                existing = UUID(str(payload["document_id"]))
                if self.authorization.can_read_document(owner_id, existing):
                    return {"document_id": str(existing), "status": "duplicate"}
            return self._do_upload(owner_id, filename, content, source)

    @staticmethod
    def _documents_with_hash(digest: str) -> list[dict]:
        with SessionLocal() as db:
            return list(db.execute(text(
                "SELECT payload FROM documents WHERE payload->>'file_hash' = :h "
                "AND payload->>'status' = 'active'"
            ), {"h": digest}).scalars().all())

    def _do_upload(self, owner_id: UUID, filename: str, content: bytes,
                   source: str) -> dict:
        clean_name = Path(filename).name.strip()[:255]
        if not clean_name:
            raise ValueError("Filename is invalid")
        document_id, version_id = uuid4(), uuid4()
        file_hash = ContentHasher.hash_bytes(content)
        pages, chunks = self._prepare_index(content, document_id, version_id)
        storage_path = self.storage.upload_pdf(document_id, version_id, content)
        try:
            reused, embedded = self._index_vectors(
                document_id, version_id, pages, chunks
            )
            document = Document(
                document_id=document_id, filename=clean_name,
                file_hash=file_hash, status="active", source=source,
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
                "status": "indexed", "pages": len(pages), "chunks": len(chunks),
                "embedded": embedded}

    async def submit_update(self, user_id: UUID, document_id: UUID,
                            filename: str, content: bytes) -> dict:
        return await run_in_threadpool(
            self._update, user_id, document_id, filename, content
        )

    def _update(self, entra_id: UUID, document_id: UUID,
                filename: str, content: bytes) -> dict:
        with self._index_lock:
            return self._do_update(entra_id, document_id, filename, content)

    @staticmethod
    def _suppress_deleted(document_id: UUID, pages: list[Page],
                          chunks: list[Chunk]) -> int:
        """Keep chunks a user deleted from coming back with a new file version.

        A new chunk with the same text on the same page as a deleted chunk is
        stored as "deleted": it is never embedded or retrieved, but it stays
        visible to editors and can be restored.
        """
        with SessionLocal() as db:
            deleted = {
                (row[0], row[1]) for row in db.execute(text(
                    "SELECT c.payload->>'content_hash', (p.payload->>'page_number')::int "
                    "FROM chunks c JOIN pages p ON p.page_id=c.page_id "
                    "WHERE c.document_id=:id AND c.payload->>'status'='deleted'"
                ), {"id": document_id})
            }
        numbers = {page.page_id: page.page_number for page in pages}
        count = 0
        for chunk in chunks:
            if (chunk.content_hash, numbers[chunk.page_id]) in deleted:
                chunk.status = "deleted"
                count += 1
        return count

    def _reusable_embeddings(self, document_id: UUID, new_chunks: list[Chunk]):
        """Embeddings of unchanged chunks, found with the existing comparator
        on (content hash, embedding schema). Returns (reuse, old_chunk_ids)."""
        with SessionLocal() as db:
            old = [dict(row) for row in db.execute(text(
                "SELECT payload FROM chunks WHERE document_id=:id "
                "AND payload->>'status'='active'"
            ), {"id": document_id}).scalars().all()]
        old_ids = [str(chunk["chunk_id"]) for chunk in old]
        vectors = {}
        for start in range(0, len(old_ids), 200):
            got = self.collection.get(
                ids=old_ids[start:start + 200], include=["embeddings"]
            )
            for chunk_id, vector in zip(got["ids"], got["embeddings"]):
                vectors[chunk_id] = [float(x) for x in vector]
        comparison = ChunkComparator.compare(
            [c for c in old if str(c["chunk_id"]) in vectors],
            [c.model_dump(mode="json") for c in new_chunks],
        )
        reuse = {
            UUID(str(pair["new_chunk"]["chunk_id"])):
                vectors[str(pair["old_chunk"]["chunk_id"])]
            for pair in comparison["unchanged"]
        }
        return reuse, old_ids

    def _do_update(self, entra_id: UUID, document_id: UUID,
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
            suppressed = self._suppress_deleted(document_id, pages, chunks)
            live = [c for c in chunks if c.status == "active"]
            storage_path = self.storage.upload_pdf(document_id, version_id, content)
            try:
                reuse, old_ids = self._reusable_embeddings(document_id, live)
                reused, embedded = self._index_vectors(
                    document_id, version_id, pages, live, reuse
                )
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
                    for table in ("pages", "chunks"):
                        db.execute(text(f"UPDATE {table} SET payload=jsonb_set(payload, '{{status}}', '\"superseded\"'::jsonb) WHERE document_id=:id AND version_id<>:version AND payload->>'status'='active'"), {"id": document_id, "version": version_id})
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
        # Old vectors are no longer authorized; remove them. A failure here
        # leaves harmless orphans that reconcile() removes.
        try:
            for start in range(0, len(old_ids), 200):
                self.collection.delete(ids=old_ids[start:start + 200])
        except Exception:
            pass
        return {"document_id": str(document_id), "version_id": str(version_id),
                "status": "updated", "pages": len(pages), "chunks": len(chunks),
                "reused": reused, "embedded": embedded,
                "suppressed": suppressed}

    # ------------------------------------------------------------------
    # Folder synchronization
    # ------------------------------------------------------------------

    def _file_hash(self, path: Path) -> str:
        info = path.stat()
        key = (info.st_size, info.st_mtime_ns)
        cached = self._hash_cache.get(path.name)
        if cached and cached[0] == key:
            return cached[1]
        digest = ContentHasher.hash_bytes(path.read_bytes())
        self._hash_cache[path.name] = (key, digest)
        return digest

    def reconcile(self) -> dict:
        """Make ChromaDB match PostgreSQL, which is authoritative.

        Vectors with no active PostgreSQL chunk are removed. Active chunks
        with no vector are re-embedded from their stored text.
        """
        with self._index_lock, self._tracer.trace_request(
            "rag.sync.reconcile", str(uuid4())
        ) as span:
            with SessionLocal() as db:
                rows = db.execute(text("""
                    SELECT c.payload AS chunk, (p.payload->>'page_number')::int AS page
                    FROM chunks c
                    JOIN pages p ON p.page_id=c.page_id
                    JOIN documents d ON d.document_id=c.document_id
                    JOIN document_versions v ON v.version_id=c.version_id
                    WHERE c.payload->>'status'='active'
                      AND p.payload->>'status'='active'
                      AND d.payload->>'status'='active'
                      AND v.payload->>'status'='active'
                """)).mappings().all()
            expected = {str(r["chunk"]["chunk_id"]): r for r in rows}

            present, offset = set(), 0
            while True:
                got = self.collection.get(include=[], limit=1000, offset=offset)
                present.update(got["ids"])
                if len(got["ids"]) < 1000:
                    break
                offset += 1000

            orphans = sorted(present - set(expected))
            for start in range(0, len(orphans), 200):
                self.collection.delete(ids=orphans[start:start + 200])

            missing = sorted(set(expected) - present)
            for start in range(0, len(missing), 64):
                batch = [expected[i] for i in missing[start:start + 64]]
                vectors = self.embedding_generator.generate(
                    [r["chunk"]["text"] for r in batch]
                )
                if len(vectors) != len(batch):
                    raise RuntimeError("Embedding service returned an incomplete batch")
                self.vector_writer.upsert_chunks([{
                    **{k: r["chunk"][k] for k in (
                        "chunk_id", "document_id", "version_id", "page_id",
                        "chunk_index", "text", "embedding_schema_id",
                        "classification")},
                    "page_number": r["page"], "embedding": vector,
                    "status": "active",
                } for r, vector in zip(batch, vectors)])

            span.set_attribute("rag.sync.orphans_removed", len(orphans))
            span.set_attribute("rag.sync.vectors_repaired", len(missing))
            return {"orphans_removed": len(orphans), "repaired": len(missing)}

    def sync_pdfs(self, owner_id: UUID, settle_seconds: float = 3.0,
                  delete_missing: bool = True, reconcile_every: int = 20) -> dict:
        """One synchronization pass over the top-level PDFs in storage.

        - new file       -> indexed
        - changed file   -> new version, unchanged chunks keep their embeddings
        - removed file   -> document deleted (after two consecutive scans)
        - same bytes     -> never indexed twice; a document the user deleted
                            is not resurrected while the file is unchanged
        Only documents created by this synchronizer are updated or deleted.
        Files are matched by SHA-256. Filenames never reach traces.
        """
        root = Path(settings.PDF_STORAGE_PATH)
        result = {"indexed": 0, "updated": 0, "deleted": 0, "unchanged": 0,
                  "pending": 0, "failed": [], "reused": 0, "embedded": 0}
        if not root.is_dir() or not os.access(root, os.R_OK | os.X_OK):
            result["failed"].append("StorageUnavailable")
            return result  # never treat an unreadable folder as "all deleted"

        with self._tracer.trace_request("rag.sync.scan", str(uuid4())) as span:
            if self._scans % reconcile_every == 0:
                try:
                    result.update(self.reconcile())
                except Exception as exc:
                    result["failed"].append(type(exc).__name__)
            self._scans += 1

            files = {p.name: p for p in sorted(root.glob("*.pdf")) if p.is_file()}
            with SessionLocal() as db:
                documents = [dict(x) for x in db.execute(text(
                    "SELECT payload FROM documents")).scalars().all()]
            active = [d for d in documents if d.get("status") == "active"]
            by_hash = {d["file_hash"]: d for d in active}
            tombstones = {(d["file_hash"], d["filename"]) for d in documents
                          if d.get("status") == "deleted"}
            managed = {d["filename"]: d for d in active
                       if d.get("source") == "folder"}

            for name, path in files.items():
                try:
                    if time.time() - path.stat().st_mtime < settle_seconds:
                        result["pending"] += 1   # still being copied
                        continue
                    digest = self._file_hash(path)
                    known = by_hash.get(digest)
                    failed = self._failures.get(name)
                    if failed and failed[0] == digest and failed[1] >= 3:
                        result["failed"].append("GaveUp")
                        continue
                    if known:
                        if known.get("filename") == name and known.get("source") != "folder":
                            self._set_source(known["document_id"], name)
                        elif known.get("source") == "folder" and known["filename"] != name \
                                and known["filename"] not in files:
                            self._set_source(known["document_id"], name)  # rename
                        result["unchanged"] += 1
                        continue
                    if (digest, name) in tombstones:
                        result["unchanged"] += 1   # deleted by a user; file unchanged
                        continue
                    content = path.read_bytes()
                    if ContentHasher.hash_bytes(content) != digest:
                        result["pending"] += 1     # changed while reading
                        self._hash_cache.pop(name, None)
                        continue
                    previous = managed.get(name)
                    if previous:
                        with self._tracer.trace_request("rag.sync.update", str(uuid4())) as op:
                            done = self._update(
                                owner_id, UUID(str(previous["document_id"])),
                                name, content)
                            op.set_attribute("rag.sync.reused", done["reused"])
                            op.set_attribute("rag.sync.embedded", done["embedded"])
                        result["updated"] += 1
                        result["reused"] += done["reused"]
                        result["embedded"] += done["embedded"]
                    else:
                        with self._tracer.trace_request("rag.sync.index", str(uuid4())) as op:
                            done = self._upload(owner_id, name, content, "folder")
                            op.set_attribute("rag.sync.status", done["status"])
                        if done["status"] == "indexed":
                            result["indexed"] += 1
                            result["embedded"] += done["embedded"]
                        else:
                            result["unchanged"] += 1
                    self._failures.pop(name, None)
                except Exception as exc:
                    result["failed"].append(type(exc).__name__)
                    count = (self._failures.get(name) or (None, 0))[1] + 1
                    self._failures[name] = (self._hash_cache.get(name, (0, None))[1], count)

            for name, doc in managed.items():
                document_id = str(doc["document_id"])
                if name in files:
                    self._missing.pop(document_id, None)
                    continue
                if not delete_missing:
                    continue
                self._missing[document_id] = self._missing.get(document_id, 0) + 1
                if self._missing[document_id] < 2:
                    continue
                try:
                    with self._tracer.trace_request("rag.sync.delete", str(uuid4())):
                        self.delete(owner_id, UUID(document_id))
                    self._missing.pop(document_id, None)
                    result["deleted"] += 1
                except Exception as exc:
                    result["failed"].append(type(exc).__name__)

            for key in ("indexed", "updated", "deleted", "unchanged", "reused", "embedded"):
                span.set_attribute(f"rag.sync.{key}", result[key])
            span.set_attribute("rag.sync.failed", len(result["failed"]))
        return result

    @staticmethod
    def _set_source(document_id, filename: str) -> None:
        with SessionLocal.begin() as db:
            db.execute(text(
                "UPDATE documents SET payload = payload || "
                "jsonb_build_object('source', 'folder', 'filename', CAST(:n AS text)) "
                "WHERE document_id = :id"
            ), {"n": filename, "id": document_id})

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

    def list_chunks(self, user_id: UUID, document_id: UUID,
                    detail: bool = False, include_deleted: bool = False) -> list[dict]:
        """Chunks of the current version that the caller may read.

        detail adds the full text and status. include_deleted also lists
        deleted chunks and needs permission to update the document.
        """
        internal_id = self._internal_user_id(user_id)
        if include_deleted:
            self.authorization.require_action(
                internal_id, PermissionAction.UPDATE, ResourceType.DOCUMENT,
                str(document_id), classification="restricted",
            )
        allowed = set(self.authorization.get_authorized_chunk_ids(internal_id))
        with SessionLocal() as db:
            rows = db.execute(text("""
                SELECT c.payload AS chunk, (p.payload->>'page_number')::int AS page_number
                FROM chunks c
                JOIN pages p ON p.page_id = c.page_id
                JOIN document_versions v ON v.version_id = c.version_id
                WHERE c.document_id = :id AND v.payload->>'status' = 'active'
                ORDER BY page_number, (c.payload->>'chunk_index')::int
            """), {"id": document_id}).mappings().all()
        chunks = []
        for row in rows:
            chunk = row["chunk"]
            visible = chunk["chunk_id"] in allowed or (
                include_deleted and chunk.get("status") == "deleted"
            )
            if not visible:
                continue
            item = {
                "chunk_id": chunk["chunk_id"],
                "page_id": chunk["page_id"],
                "page_number": row["page_number"],
                "preview": chunk["text"][:200],
            }
            if detail:
                item.update({
                    "text": chunk["text"],
                    "status": chunk.get("status", "active"),
                    "edited": bool(chunk.get("edited")),
                })
            chunks.append(item)
        if not chunks and not include_deleted:
            raise LookupError("Document not found")
        return chunks

    # ------------------------------------------------------------------
    # Chunk editing
    # ------------------------------------------------------------------

    MAX_CHUNK_CHARACTERS = 10000

    def update_chunk(self, user_id: UUID, chunk_id: UUID, new_text: str) -> dict:
        if not isinstance(new_text, str) or not new_text.strip():
            raise ValueError("Chunk text cannot be empty")
        if len(new_text) > self.MAX_CHUNK_CHARACTERS:
            raise ValueError("Chunk text is too long")
        return self._modify_chunk(user_id, chunk_id, "update", new_text.strip())

    def restore_chunk(self, user_id: UUID, chunk_id: UUID) -> dict:
        return self._modify_chunk(user_id, chunk_id, "restore")

    def reindex_chunk(self, user_id: UUID, chunk_id: UUID) -> dict:
        return self._modify_chunk(user_id, chunk_id, "reindex")

    def _modify_chunk(self, user_id: UUID, chunk_id: UUID, operation: str,
                      new_text: str | None = None) -> dict:
        """Edit, restore or re-embed one chunk, keeping both stores in step.

        The embedding is computed first, so a failure changes nothing. The
        vector is then written, PostgreSQL commits (with the audit row), and
        if that commit fails the previous vector is put back.
        """
        internal_id = self._internal_user_id(user_id)
        audit = {"update": AuditAction.CHUNK_UPDATE,
                 "restore": AuditAction.CHUNK_RESTORE,
                 "reindex": AuditAction.CHUNK_REINDEX}[operation]
        with self._index_lock, self._tracer.trace_request(
            f"rag.chunk.{operation}", str(uuid4())
        ):
            with SessionLocal() as db:
                row = db.execute(text("""
                    SELECT c.payload AS chunk, (p.payload->>'page_number')::int AS page,
                           p.payload->>'status' AS page_status,
                           v.payload->>'status' AS version_status,
                           d.payload->>'status' AS document_status
                    FROM chunks c
                    JOIN pages p ON p.page_id = c.page_id
                    JOIN document_versions v ON v.version_id = c.version_id
                    JOIN documents d ON d.document_id = c.document_id
                    WHERE c.chunk_id = :id
                """), {"id": chunk_id}).mappings().first()
            if row is None:
                raise LookupError("Chunk not found")
            chunk = dict(row["chunk"])

            self.authorization.require_action(
                internal_id, PermissionAction.UPDATE, ResourceType.DOCUMENT,
                str(chunk["document_id"]), classification="restricted",
            )
            if self.authorization.has_explicit_deny(
                internal_id, PermissionAction.UPDATE, ResourceType.CHUNK,
                str(chunk_id), classification="restricted",
            ):
                raise PermissionError("Chunk update is not authorized")

            if (row["document_status"], row["version_status"],
                    row["page_status"]) != ("active",) * 3:
                raise LookupError("Chunk is not part of the current document")
            wanted = "deleted" if operation == "restore" else "active"
            if chunk.get("status") != wanted:
                raise ValueError(f"Chunk must be {wanted} to {operation} it")

            if operation == "update":
                chunk["text"] = new_text
                chunk["content_hash"] = ContentHasher.hash_text(new_text)
                chunk["edited"] = True
            chunk["status"] = "active"

            vectors = self.embedding_generator.generate([chunk["text"]])
            if len(vectors) != 1:
                raise RuntimeError("Embedding service returned an incomplete batch")
            previous = self.collection.get(
                ids=[str(chunk_id)],
                include=["embeddings", "documents", "metadatas"],
            )
            self.vector_writer.upsert_chunks([{
                **{k: chunk[k] for k in (
                    "chunk_id", "document_id", "version_id", "page_id",
                    "chunk_index", "text", "embedding_schema_id", "classification")},
                "page_number": row["page"], "embedding": vectors[0],
                "status": "active",
            }])
            try:
                with SessionLocal.begin() as db:
                    if operation != "reindex":
                        db.execute(text(
                            "UPDATE chunks SET payload=CAST(:p AS JSONB) WHERE chunk_id=:id"
                        ), {"p": json.dumps(chunk), "id": chunk_id})
                    self._record_audit(
                        db, internal_id, audit, AuditResourceType.CHUNK, chunk_id
                    )
            except Exception:
                try:
                    if len(previous["ids"]):
                        self.collection.upsert(
                            ids=previous["ids"],
                            embeddings=[[float(x) for x in e]
                                        for e in previous["embeddings"]],
                            documents=previous["documents"],
                            metadatas=previous["metadatas"],
                        )
                    else:
                        self.collection.delete(ids=[str(chunk_id)])
                finally:
                    pass
                raise
        return {"chunk_id": str(chunk_id), "status": f"{operation}d"
                if operation != "reindex" else "reindexed"}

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
