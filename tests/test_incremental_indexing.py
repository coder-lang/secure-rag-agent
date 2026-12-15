"""Incremental indexing: the planner, and what a live update really does."""

import os
from uuid import UUID

import pytest

from app.indexing.incremental_indexer import IncrementalIndexer
from tests.test_pdf_deletion import _retire_existing_documents


def chunk(h, schema="s1"):
    return {"content_hash": h, "embedding_schema_id": schema}


def test_plan_reuses_unchanged_and_embeds_only_changes():
    plan = IncrementalIndexer().plan_chunks(
        [chunk("a"), chunk("b"), chunk("c")],
        [chunk("a"), chunk("c"), chunk("d")],
    )
    assert [c["new_chunk"]["content_hash"] for c in plan["reuse_embeddings"]] == ["a", "c"]
    assert [c["content_hash"] for c in plan["generate_embeddings"]] == ["d"]
    assert [c["content_hash"] for c in plan["obsolete_chunks"]] == ["b"]


def test_new_embedding_model_forces_reembedding():
    plan = IncrementalIndexer().plan_chunks([chunk("a", "old")], [chunk("a", "new")])
    assert plan["reuse_embeddings"] == []
    assert len(plan["generate_embeddings"]) == 1


def test_page_plan():
    page = lambda n, h: {"page_id": str(n), "page_number": n, "content_hash": h}
    plan = IncrementalIndexer().plan_pages(
        [page(1, "a"), page(2, "b")], [page(1, "a"), page(2, "x")]
    )
    assert len(plan["reuse_pages"]) == 1
    assert len(plan["process_pages"]) == 1


@pytest.mark.skipif(os.getenv("RUNTIME_TESTS") != "1", reason="RUNTIME_TESTS=1 is not set")
@pytest.mark.asyncio
async def test_new_pdf_is_added_without_rebuilding_existing_vectors():
    from tests.test_pdf_deletion import StubEmbeddings, pdf  # noqa: F401
    import secrets
    from uuid import uuid4

    from sqlalchemy import text

    from app.authentication.custom_auth import CustomAuthService
    from app.config import settings
    from app.metadata_db.postgres_connection import SessionLocal
    from app.services.authorization_service import AuthorizationService
    from app.services.runtime_services import RuntimeServices
    from app.services.user_resolver import UserResolver
    from app.vector_db.chroma_client import ChromaClient
    from app.vector_db.collection_manager import CollectionManager

    import tempfile

    settings.PDF_STORAGE_PATH = tempfile.mkdtemp()
    client = ChromaClient().get_client()
    name = f"test_{uuid4().hex}"
    collection = CollectionManager(client).create_collection(name)
    try:
        CustomAuthService().ensure_initial_admin(
            f"a_{uuid4().hex[:8]}", secrets.token_urlsafe(20)
        )
        with SessionLocal() as db:
            admin = db.execute(text(
                "SELECT ur.user_id FROM user_roles ur JOIN roles r USING (role_id) "
                "WHERE r.payload->>'role_name' = 'admin' LIMIT 1"
            )).scalar_one()

        _retire_existing_documents()

        class Counting(StubEmbeddings):
            calls = 0

            def generate(self, texts):
                Counting.calls += len(texts)
                return super().generate(texts)

        runtime = RuntimeServices(
            None, UserResolver(SessionLocal, UUID(int=0)),
            AuthorizationService(SessionLocal), collection, Counting(),
        )

        first = await runtime.upload(admin, "a.pdf", pdf("one", "two"))
        before = collection.get()
        second = await runtime.upload(admin, "b.pdf", pdf("three"))

        # Adding a PDF embeds only the new PDF and leaves old vectors as they were.
        assert Counting.calls == first["chunks"] + second["chunks"]
        after = collection.get(ids=before["ids"])
        assert after["ids"] == before["ids"]
        assert collection.count() == first["chunks"] + second["chunks"]

        # An update of unchanged content re-embeds nothing.
        calls = Counting.calls
        updated = await runtime.submit_update(
            admin, UUID(first["document_id"]), "a.pdf", pdf("one", "two")
        )
        assert Counting.calls == calls
        assert (updated["reused"], updated["embedded"]) == (updated["chunks"], 0)
    finally:
        client.delete_collection(name)
