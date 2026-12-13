import pymupdf as fitz
import pytest
from uuid import uuid4

from app.ingestion.page_extractor import PageExtractor
from app.ingestion.pdf_extractor import PDFExtractor
from app.ingestion.text_chunker import TextChunker
from app.ingestion.text_cleaner import TextCleaner
from app.authorization.permission_filter import PermissionFilter
from app.models.permission import (
    Permission,
    PermissionAction,
    PermissionEffect,
    PrincipalType,
    ResourceType,
)
from app.services.runtime_services import RuntimeServices
from app.guardrails.retrieval_guardrail import RetrievalGuardrail
from app.vector_db.vector_writer import VectorWriter


def make_pdf(text: str | None = "Secure RAG test document") -> bytes:
    document = fitz.open()
    page = document.new_page()
    if text:
        page.insert_text((72, 72), text)
    result = document.tobytes()
    document.close()
    return result


def make_service() -> RuntimeServices:
    service = RuntimeServices.__new__(RuntimeServices)
    service.pdf_extractor = PDFExtractor()
    service.page_extractor = PageExtractor()
    service.text_cleaner = TextCleaner()
    service.chunker = TextChunker(chunk_size=64, chunk_overlap=4)
    return service


def test_pdf_extraction_builds_scoped_chunks():
    pages, chunks = make_service()._prepare_index(
        make_pdf("A confidential contract has an effective date."),
        document_id=uuid4(),
        version_id=uuid4(),
    )

    assert len(pages) == 1
    assert pages[0].page_number == 1
    assert chunks
    assert chunks[0].classification == "restricted"
    assert chunks[0].classification_status == "verified"
    assert chunks[0].information_ids == []
    assert chunks[0].page_id == pages[0].page_id


def test_pdf_with_no_extractable_text_is_rejected():
    with pytest.raises(ValueError, match="no extractable text"):
        make_service()._prepare_index(
            make_pdf(None),
            document_id=uuid4(),
            version_id=uuid4(),
        )


def test_non_pdf_input_is_rejected():
    with pytest.raises(ValueError, match="signature"):
        make_service()._prepare_index(
            b"not a pdf",
            document_id=uuid4(),
            version_id=uuid4(),
        )


def test_pdf_page_count_limit_is_enforced():
    with pytest.raises(ValueError, match="page-count limit"):
        PDFExtractor().open_pdf(make_pdf(), max_pages=0)


def test_owner_permissions_are_document_scoped():
    owner_id = uuid4()
    document_id = uuid4()
    permissions = RuntimeServices._owner_permissions(owner_id, document_id)

    assert {permission.action for permission in permissions} == {
        PermissionAction.READ,
        PermissionAction.UPDATE,
        PermissionAction.DELETE,
        PermissionAction.MANAGE_PERMISSIONS,
    }
    assert all(permission.resource_id == str(document_id) for permission in permissions)
    assert all(permission.principal_type == PrincipalType.USER for permission in permissions)
    assert all(permission.effect == PermissionEffect.ALLOW for permission in permissions)


def test_upload_permission_is_not_implicitly_granted():
    permissions = RuntimeServices._owner_permissions(uuid4(), uuid4())
    assert all(permission.action != PermissionAction.UPLOAD for permission in permissions)


def test_authorization_filter_requires_explicit_allow_and_honors_deny():
    user_id = uuid4()
    document_id = uuid4()
    page_id = uuid4()
    chunk_id = uuid4()
    chunk = {
        "chunk_id": str(chunk_id),
        "document_id": str(document_id),
        "page_id": str(page_id),
        "status": "active",
        "classification": "restricted",
        "classification_status": "verified",
        "information_ids": [],
    }
    allow = Permission(
        principal_type=PrincipalType.USER,
        principal_id=str(user_id),
        resource_type=ResourceType.DOCUMENT,
        resource_id=str(document_id),
        action=PermissionAction.READ,
        effect=PermissionEffect.ALLOW,
    )
    authorizer = PermissionFilter()
    assert authorizer.authorized_chunk_ids(
        user_id, [], [chunk], [allow]
    ) == [str(chunk_id)]
    assert authorizer.authorized_chunk_ids(
        user_id, [], [chunk], []
    ) == []

    deny = Permission.model_validate({
        **allow.model_dump(),
        "permission_id": uuid4(),
        "effect": PermissionEffect.DENY,
    })
    assert authorizer.authorized_chunk_ids(
        user_id, [], [chunk], [allow, deny]
    ) == []


def test_indexed_vectors_pass_the_retrieval_guardrail():
    class _Collection:
        def upsert(self, **kwargs):
            self.saved = kwargs

    class _Embeddings:
        def generate(self, texts):
            return [[1.0, 0.0] for _ in texts]

    service = make_service()
    collection = _Collection()
    service.vector_writer = VectorWriter(collection)
    service.embedding_generator = _Embeddings()
    document_id, version_id = uuid4(), uuid4()
    pages, chunks = service._prepare_index(make_pdf(), document_id, version_id)
    service._index_vectors(document_id, version_id, pages, chunks)

    chunk_id = collection.saved["ids"][0]
    result = RetrievalGuardrail().validate(
        chunks=[{"chunk_id": chunk_id, "text": collection.saved["documents"][0],
                 "metadata": collection.saved["metadatas"][0]}],
        authorized_chunk_ids={chunk_id},
    )
    assert result["allowed"] and result["chunks"]
