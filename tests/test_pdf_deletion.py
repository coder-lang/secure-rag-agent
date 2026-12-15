"""Runtime integration: upload, versioning, granular deletion, isolation.

Needs disposable PostgreSQL (schema initialized) and ChromaDB:
set RUNTIME_TESTS=1 with DATABASE_URL/CHROMA_HOST/CHROMA_PORT pointing at them.
Never point these at production: the test uses its own collection and users,
but the database is shared.
"""

import hashlib
import os
import secrets
from uuid import UUID, uuid4

import pymupdf
import pytest
from sqlalchemy import text

pytestmark = pytest.mark.skipif(
    os.getenv("RUNTIME_TESTS") != "1", reason="RUNTIME_TESTS=1 is not set"
)


def pdf(*pages: str) -> bytes:
    document = pymupdf.open()
    for body in pages:
        document.new_page().insert_text((72, 72), body)
    data = document.tobytes()
    document.close()
    return data


class StubEmbeddings:
    """Deterministic vectors; no Azure call."""

    calls = 0

    def generate(self, texts):
        self.calls += len(texts)
        return [
            [b / 255 for b in hashlib.sha256(t.encode()).digest()] for t in texts
        ]


def _retire_existing_documents():
    """Start from an empty index: mark documents left by earlier tests deleted.

    Reconcile treats PostgreSQL as authoritative, so documents from earlier
    tests would otherwise be re-embedded into this test's fresh collection.
    Only for the disposable database these tests require.
    """
    from app.metadata_db.postgres_connection import SessionLocal

    with SessionLocal.begin() as db:
        db.execute(text(
            "UPDATE documents SET payload = jsonb_set(payload, '{status}', '\"deleted\"')"
            " WHERE payload->>'status' = 'active'"
        ))


@pytest.fixture
def env(tmp_path):
    from app.authentication.custom_auth import CustomAuthService
    from app.metadata_db.postgres_connection import SessionLocal
    from app.services.authorization_service import AuthorizationService
    from app.services.runtime_services import RuntimeServices
    from app.services.user_resolver import UserResolver
    from app.config import settings
    from app.vector_db.chroma_client import ChromaClient
    from app.vector_db.collection_manager import CollectionManager

    settings.PDF_STORAGE_PATH = str(tmp_path)
    _retire_existing_documents()
    name = f"test_{uuid4().hex}"
    client = ChromaClient().get_client()
    collection = CollectionManager(client).create_collection(name)
    auth = CustomAuthService()
    auth.ensure_initial_admin(f"admin_{uuid4().hex[:8]}", secrets.token_urlsafe(20))
    with SessionLocal() as db:
        # The database may already hold an admin from an earlier test.
        admin = db.execute(text(
            "SELECT ur.user_id FROM user_roles ur JOIN roles r USING (role_id) "
            "WHERE r.payload->>'role_name' = 'admin' LIMIT 1"
        )).scalar_one()
    resolver = UserResolver(SessionLocal, UUID(int=0))
    authz = AuthorizationService(SessionLocal)
    runtime = RuntimeServices(None, resolver, authz, collection, StubEmbeddings())
    other = auth.create_user(
        admin, f"u_{uuid4().hex[:8]}", secrets.token_urlsafe(20), allow_upload=True
    )
    yield runtime, authz, collection, admin, other
    client.delete_collection(name)


def authorized(authz, user):
    return {str(c) for c in authz.get_authorized_chunk_ids(user)}


@pytest.mark.asyncio
async def test_lifecycle_and_isolation(env):
    runtime, authz, collection, owner, other = env

    # Upload: chunks are indexed, active, and visible only to the owner.
    up = await runtime.upload(owner, "a.pdf", pdf("alpha page one", "beta page two"))
    doc = UUID(up["document_id"])
    assert (up["pages"], collection.count()) == (2, up["chunks"])
    owned = {c["chunk_id"] for c in runtime.list_chunks(owner, doc)}
    assert len(owned) == up["chunks"]
    assert authorized(authz, other) == set()
    with pytest.raises(PermissionError):
        runtime.delete(other, doc)
    with pytest.raises(LookupError):
        runtime.list_chunks(other, doc)

    # Versioned update: the new version replaces the old one.
    upd = await runtime.submit_update(owner, doc, "a.pdf", pdf("gamma one", "gamma two", "gamma three"))
    assert upd["status"] == "updated"
    after_update = {c["chunk_id"] for c in runtime.list_chunks(owner, doc)}
    assert after_update and after_update.isdisjoint(owned)
    versions = runtime.list_authorized(owner)
    assert [d["document_id"] for d in versions].count(str(doc)) == 1

    # Granular deletion: one chunk, one page, then the whole document.
    chunks = runtime.list_chunks(owner, doc)
    victim = chunks[0]["chunk_id"]
    runtime.delete_chunk(owner, UUID(victim))
    assert victim not in authorized(authz, owner)
    assert collection.get(ids=[victim])["ids"] == []
    with pytest.raises(PermissionError):
        runtime.delete_chunk(other, UUID(chunks[-1]["chunk_id"]))

    page = UUID(chunks[-1]["page_id"])
    runtime.delete_page(owner, page)
    assert all(
        c not in authorized(authz, owner)
        for c in (x["chunk_id"] for x in chunks if x["page_id"] == str(page))
    )

    up2 = await runtime.upload(owner, "b.pdf", pdf("delta"))
    runtime.delete(owner, UUID(up2["document_id"]))
    assert not any(
        d["document_id"] == up2["document_id"] for d in runtime.list_authorized(owner)
    )
    assert collection.get(where={"document_id": up2["document_id"]})["ids"] == []

    # Permission grant is the only way another user gains access.
    runtime.create_permission(owner, {
        "principal_type": "user", "principal_id": str(other),
        "resource_type": "document", "resource_id": str(doc),
        "action": "read", "effect": "allow",
    })
    assert authorized(authz, other) <= authorized(authz, owner)
    assert authorized(authz, other)


@pytest.mark.asyncio
async def test_rejects_invalid_uploads(env):
    runtime, _, collection, owner, other = env
    for bad in (b"not a pdf", b"", pdf("")):
        with pytest.raises(Exception):
            await runtime.upload(owner, "x.pdf", bad)
    assert collection.count() == 0
    # A user without the UPLOAD permission cannot upload.
    with pytest.raises(PermissionError):
        await runtime.upload(uuid4(), "x.pdf", pdf("text"))


def pg_active_chunks(document_ids=None):
    from app.metadata_db.postgres_connection import SessionLocal

    with SessionLocal() as db:
        rows = db.execute(text(
            "SELECT c.chunk_id::text FROM chunks c "
            "JOIN pages p USING (page_id) JOIN documents d ON d.document_id=c.document_id "
            "JOIN document_versions v ON v.version_id=c.version_id "
            "WHERE c.payload->>'status'='active' AND p.payload->>'status'='active' "
            "AND d.payload->>'status'='active' AND v.payload->>'status'='active'"
        )).scalars().all()
    return set(rows)


def vector_ids(collection):
    return set(collection.get(include=[])["ids"])


def sync(runtime, owner, **kw):
    return runtime.sync_pdfs(owner, settle_seconds=0, **kw)


@pytest.mark.asyncio
async def test_folder_sync_end_to_end(env, tmp_path):
    runtime, authz, collection, owner, other = env
    counting = runtime.embedding_generator
    calls = lambda: counting.calls

    # Added: new files are indexed; PostgreSQL and ChromaDB agree.
    (tmp_path / "a.pdf").write_bytes(pdf("a one", "a two", "a three"))
    (tmp_path / "b.pdf").write_bytes(pdf("b one"))
    (tmp_path / "notes.txt").write_text("ignored")
    r = sync(runtime, owner)
    assert (r["indexed"], r["failed"]) == (2, [])
    assert vector_ids(collection) == pg_active_chunks() and collection.count() == 4

    # Unchanged rescan: no work, no embedding calls.
    before = calls()
    r = sync(runtime, owner)
    assert (r["indexed"], r["updated"], r["unchanged"]) == (0, 0, 2)
    assert calls() == before

    # Duplicate bytes under another name or through the API are not indexed twice.
    (tmp_path / "copy.pdf").write_bytes((tmp_path / "a.pdf").read_bytes())
    r = sync(runtime, owner)
    assert r["indexed"] == 0 and collection.count() == 4
    dup = await runtime.upload(owner, "again.pdf", (tmp_path / "a.pdf").read_bytes())
    assert dup["status"] == "duplicate" and collection.count() == 4
    (tmp_path / "copy.pdf").unlink()
    sync(runtime, owner); sync(runtime, owner)   # copy.pdf was never managed
    assert collection.count() == 4

    # Modified: only changed chunks are embedded; old vectors are removed.
    old_ids = vector_ids(collection)
    before = calls()
    (tmp_path / "a.pdf").write_bytes(pdf("a one", "a CHANGED", "a three"))
    r = sync(runtime, owner)
    assert (r["updated"], r["reused"], r["embedded"]) == (1, 2, 1)
    assert calls() - before == 1
    assert vector_ids(collection) == pg_active_chunks() and collection.count() == 4
    assert len(old_ids - vector_ids(collection)) == 3     # a's old version is gone
    assert runtime.reconcile() == {"orphans_removed": 0, "repaired": 0}

    # Granular deletion persists across rescans while the file is unchanged.
    a_doc = next(d for d in runtime.list_authorized(owner) if d["filename"] == "a.pdf")
    chunks = runtime.list_chunks(owner, UUID(a_doc["document_id"]))
    with pytest.raises(PermissionError):
        runtime.delete_chunk(other, UUID(chunks[0]["chunk_id"]))
    runtime.delete_chunk(owner, UUID(chunks[0]["chunk_id"]))
    sync(runtime, owner)
    assert chunks[0]["chunk_id"] not in vector_ids(collection)
    assert collection.count() == 3

    # A document deleted through the API is not resurrected from its old file.
    b_doc = next(d for d in runtime.list_authorized(owner) if d["filename"] == "b.pdf")
    runtime.delete(owner, UUID(b_doc["document_id"]))
    r = sync(runtime, owner)
    assert r["indexed"] == 0 and collection.count() == 2
    (tmp_path / "b.pdf").write_bytes(pdf("b new content"))   # but a new file is
    assert sync(runtime, owner)["indexed"] == 1

    # Reconcile repairs drift in both directions.
    victim = sorted(vector_ids(collection))[0]
    collection.delete(ids=[victim])
    collection.add(ids=["11111111-1111-1111-1111-111111111111"],
                   embeddings=[[0.1] * 32], documents=["stray"],
                   metadatas=[{"chunk_id": "11111111-1111-1111-1111-111111111111"}])
    assert runtime.reconcile() == {"orphans_removed": 1, "repaired": 1}
    assert vector_ids(collection) == pg_active_chunks()

    # Removed files delete their document, but only on the second scan.
    (tmp_path / "b.pdf").unlink()
    assert sync(runtime, owner)["deleted"] == 0
    assert sync(runtime, owner)["deleted"] == 1
    assert vector_ids(collection) == pg_active_chunks()
    assert not any(d["filename"] == "b.pdf" for d in runtime.list_authorized(owner))

    # A file that comes back before the second scan is kept.
    (tmp_path / "a.pdf").rename(tmp_path / "a.moved")
    sync(runtime, owner)
    (tmp_path / "a.moved").rename(tmp_path / "a.pdf")
    assert sync(runtime, owner)["deleted"] == 0
    assert any(d["filename"] == "a.pdf" for d in runtime.list_authorized(owner))


@pytest.mark.asyncio
async def test_folder_sync_failures_are_contained(env, tmp_path, monkeypatch):
    from app.config import settings

    runtime, authz, collection, owner, _ = env
    (tmp_path / "good.pdf").write_bytes(pdf("good one"))
    (tmp_path / "broken.pdf").write_bytes(b"not a pdf")
    r = sync(runtime, owner)
    assert r["indexed"] == 1 and len(r["failed"]) == 1
    assert collection.count() == 1                       # nothing from broken.pdf
    for _ in range(3):
        sync(runtime, owner)
    assert "GaveUp" in sync(runtime, owner)["failed"]    # stops retrying

    # Files still being written are left for the next pass.
    (tmp_path / "late.pdf").write_bytes(pdf("late"))
    assert runtime.sync_pdfs(owner, settle_seconds=3600)["pending"] == 3

    # An embedding outage leaves nothing half-indexed and is retried later.
    def down(texts):
        raise TimeoutError()
    monkeypatch.setattr(runtime.embedding_generator, "generate", down)
    r = sync(runtime, owner)
    assert r["indexed"] == 0 and "TimeoutError" in r["failed"]
    assert vector_ids(collection) == pg_active_chunks()
    monkeypatch.undo()
    assert sync(runtime, owner)["indexed"] == 1          # late.pdf, after recovery

    # An unavailable folder never causes deletions.
    monkeypatch.setattr(settings, "PDF_STORAGE_PATH", str(tmp_path / "gone"))
    assert sync(runtime, owner)["failed"] == ["StorageUnavailable"]
    monkeypatch.undo()
    assert collection.count() == 2


def audit_actions(chunk_id):
    from app.metadata_db.postgres_connection import SessionLocal

    with SessionLocal() as db:
        return sorted(db.execute(text(
            "SELECT payload->>'action' FROM audit_events "
            "WHERE payload->>'resource_id' = :id AND payload->>'action' LIKE 'chunk_%'"
        ), {"id": str(chunk_id)}).scalars().all())


def vector(collection, chunk_id):
    got = collection.get(ids=[chunk_id], include=["embeddings", "documents"])
    if not len(got["ids"]):
        return None
    return got["documents"][0], [float(x) for x in got["embeddings"][0]]


@pytest.mark.asyncio
async def test_chunk_management(env, tmp_path, monkeypatch):
    runtime, authz, collection, owner, other = env
    (tmp_path / "doc.pdf").write_bytes(pdf("alpha text", "beta text", "gamma text"))
    assert sync(runtime, owner)["indexed"] == 1
    doc = UUID(runtime.list_authorized(owner)[0]["document_id"])

    # View: full text and status; deleted chunks need update permission.
    chunks = runtime.list_chunks(owner, doc, detail=True)
    assert [c["status"] for c in chunks] == ["active"] * 3
    assert chunks[1]["text"].strip() == "beta text"
    with pytest.raises(LookupError):
        runtime.list_chunks(other, doc, detail=True)
    for call in (
        lambda: runtime.list_chunks(other, doc, include_deleted=True),
        lambda: runtime.update_chunk(other, UUID(chunks[0]["chunk_id"]), "x"),
        lambda: runtime.restore_chunk(other, UUID(chunks[0]["chunk_id"])),
        lambda: runtime.reindex_chunk(other, UUID(chunks[0]["chunk_id"])),
    ):
        with pytest.raises(PermissionError):
            call()

    # Edit: text, hash, vector and audit row all change together.
    target = chunks[1]["chunk_id"]
    old_text, old_vec = vector(collection, target)
    runtime.update_chunk(owner, UUID(target), "  beta text, corrected  ")
    new_text, new_vec = vector(collection, target)
    assert new_text == "beta text, corrected" and new_vec != old_vec
    edited = next(c for c in runtime.list_chunks(owner, doc, detail=True)
                  if c["chunk_id"] == target)
    assert edited["text"] == "beta text, corrected" and edited["edited"]
    assert audit_actions(target) == ["chunk_update"]
    for bad in ("", "   ", "x" * 10001):
        with pytest.raises(ValueError):
            runtime.update_chunk(owner, UUID(target), bad)
    with pytest.raises(LookupError):
        runtime.update_chunk(owner, uuid4(), "missing")

    # A failed commit restores the previous vector.
    import app.services.runtime_services as module

    real = module.SessionLocal
    calls = {"n": 0}

    class Flaky:
        def __call__(self):
            return real()

        def begin(self):
            calls["n"] += 1
            raise RuntimeError("database down")
    monkeypatch.setattr(module, "SessionLocal", Flaky())
    with pytest.raises(RuntimeError):
        runtime.update_chunk(owner, UUID(target), "this must not stick")
    monkeypatch.undo()
    assert vector(collection, target)[0] == "beta text, corrected"
    assert audit_actions(target) == ["chunk_update"]

    # Embedding outage changes nothing.
    monkeypatch.setattr(runtime.embedding_generator, "generate",
                        lambda texts: (_ for _ in ()).throw(TimeoutError()))
    with pytest.raises(TimeoutError):
        runtime.update_chunk(owner, UUID(target), "never stored")
    monkeypatch.undo()
    assert vector(collection, target)[0] == "beta text, corrected"

    # Reindex repairs a missing vector from the stored text.
    collection.delete(ids=[target])
    runtime.reindex_chunk(owner, UUID(target))
    assert vector(collection, target)[0] == "beta text, corrected"
    assert audit_actions(target) == ["chunk_reindex", "chunk_update"]
    with pytest.raises(ValueError):
        runtime.restore_chunk(owner, UUID(target))      # not deleted

    # Delete, then restore.
    victim = chunks[2]["chunk_id"]
    runtime.delete_chunk(owner, UUID(victim))
    assert vector(collection, victim) is None
    listed = runtime.list_chunks(owner, doc, detail=True, include_deleted=True)
    assert next(c for c in listed if c["chunk_id"] == victim)["status"] == "deleted"
    assert victim not in {c["chunk_id"] for c in runtime.list_chunks(owner, doc)}
    with pytest.raises(ValueError):
        runtime.reindex_chunk(owner, UUID(victim))      # deleted chunks stay out

    # Automatic indexing never brings a deleted chunk back, even when the
    # file changes and a new version is built.
    (tmp_path / "doc.pdf").write_bytes(pdf("alpha CHANGED", "beta text", "gamma text"))
    r = sync(runtime, owner)
    assert r["updated"] == 1
    new_ids = {c["chunk_id"] for c in runtime.list_chunks(owner, doc, detail=True)}
    assert len(new_ids) == 2 and vector_ids(collection) == pg_active_chunks()
    assert not any(v == "gamma text" for v in
                   (collection.get(ids=list(new_ids))["documents"]))
    again = runtime.list_chunks(owner, doc, detail=True, include_deleted=True)
    gone = [c for c in again if c["status"] == "deleted"]
    assert len(gone) == 1 and gone[0]["text"].strip() == "gamma text"
    assert runtime.reconcile() == {"orphans_removed": 0, "repaired": 0}

    # Restore the suppressed chunk in the new version.
    runtime.restore_chunk(owner, UUID(gone[0]["chunk_id"]))
    assert vector(collection, gone[0]["chunk_id"])[0].strip() == "gamma text"
    assert vector_ids(collection) == pg_active_chunks()
    assert audit_actions(gone[0]["chunk_id"]) == ["chunk_restore"]
    assert sync(runtime, owner)["updated"] == 0         # restore survives rescans

    # Granting update permission is what enables another user.
    runtime.create_permission(owner, {
        "principal_type": "user", "principal_id": str(other),
        "resource_type": "document", "resource_id": str(doc),
        "action": "read", "effect": "allow",
    })
    with pytest.raises(PermissionError):
        runtime.update_chunk(other, UUID(gone[0]["chunk_id"]), "read-only user")
