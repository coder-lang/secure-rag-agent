from app.ingestion.content_hasher import ContentHasher


class DuplicateDetector:
    """Detects duplicate PDFs using file content hashes."""

    def __init__(self):
        self.hasher = ContentHasher()

    def calculate_hash(self, pdf_bytes: bytes) -> str:
        """Generate SHA-256 hash of a PDF file."""

        return self.hasher.hash_bytes(pdf_bytes)

    def is_duplicate(
        self,
        pdf_bytes: bytes,
        existing_hashes: set[str]
    ) -> bool:
        """Check whether the exact PDF already exists."""

        new_hash = self.calculate_hash(pdf_bytes)

        return new_hash in existing_hashes

    def find_duplicate(
        self,
        pdf_bytes: bytes,
        existing_documents: list[dict]
    ) -> dict | None:
        """Find an existing document with identical file bytes."""

        new_hash = self.calculate_hash(pdf_bytes)

        for document in existing_documents:

            if document.get("file_hash") == new_hash:
                return document

        return None