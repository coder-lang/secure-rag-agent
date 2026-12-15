"""Command-line client for the running API.

    python rag.py upload data/pdfs/file.pdf     add a PDF (existing ones stay indexed)
    python rag.py docs                          list documents and their IDs
    python rag.py ask "your question"
    python rag.py chunks DOC_ID [PAGE]          list page and chunk IDs
    python rag.py update DOC_ID new.pdf         replace a document with a new version
    python rag.py delete-doc DOC_ID
    python rag.py delete-page PAGE_ID
    python rag.py delete-chunk CHUNK_ID

Signs in with RAG_USERNAME / RAG_PASSWORD if set, otherwise with
INITIAL_ADMIN_USERNAME / INITIAL_ADMIN_PASSWORD from .env.
"""

import hashlib
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
API = os.getenv("RAG_API_URL", "http://127.0.0.1:8510/api/v1")


def check(response: httpx.Response) -> dict:
    if response.is_success:
        return response.json()
    sys.exit(f"Error {response.status_code}: {response.text[:500]}")


def connect() -> httpx.Client:
    client = httpx.Client(base_url=API, timeout=900)
    token = check(client.post("/auth/login", json={
        "username": os.getenv("RAG_USERNAME") or os.getenv("INITIAL_ADMIN_USERNAME"),
        "password": os.getenv("RAG_PASSWORD") or os.getenv("INITIAL_ADMIN_PASSWORD"),
    }))["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def pdf(path: str) -> dict:
    file = Path(path)
    return {"file": (file.name, file.read_bytes(), "application/pdf")}


def main() -> None:
    args = sys.argv[1:]
    expected = {"upload": (1,), "docs": (0,), "ask": (1,), "chunks": (1, 2),
                "update": (2,), "delete-doc": (1,), "delete-page": (1,),
                "delete-chunk": (1,)}
    if not args or len(args) - 1 not in expected.get(args[0], ()):
        sys.exit(__doc__)
    command, rest = args[0], args[1:]
    client = connect()

    if command == "upload":
        files = pdf(rest[0])
        digest = hashlib.sha256(files["file"][1]).hexdigest()
        for doc in check(client.get("/documents"))["documents"]:
            if doc["file_hash"] == digest:
                sys.exit(f"Already indexed as {doc['document_id']}")
        print(check(client.post("/documents", files=files)))
    elif command == "docs":
        for doc in check(client.get("/documents"))["documents"]:
            print(doc["document_id"], doc["filename"])
    elif command == "ask":
        result = check(client.post("/ask", json={"question": rest[0], "top_k": 8}))
        print(result.get("answer") or f"Blocked: {result.get('reason')}")
        pages = sorted({c["page_number"] for c in result.get("citations", [])})
        print("\nSource pages:", pages)
    elif command == "chunks":
        for c in check(client.get(f"/documents/{rest[0]}/chunks"))["chunks"]:
            if len(rest) == 1 or c["page_number"] == int(rest[1]):
                print(f"page {c['page_number']}  page_id {c['page_id']}  "
                      f"chunk_id {c['chunk_id']}\n    {' '.join(c['preview'].split())[:120]}")
    elif command == "update":
        print(check(client.put(f"/documents/{rest[0]}", files=pdf(rest[1]))))
    else:
        kind = {"delete-doc": "documents", "delete-page": "pages",
                "delete-chunk": "chunks"}[command]
        print(check(client.delete(f"/{kind}/{rest[0]}")))


if __name__ == "__main__":
    main()
