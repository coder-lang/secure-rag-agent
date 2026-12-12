class RetrievalGuardrail:
    """Checks retrieved chunks against verified authorization results."""

    def validate(
        self,
        chunks: list[dict],
        authorized_chunk_ids: set[str],
    ) -> dict:

        if not authorized_chunk_ids:
            return {
                "allowed": False,
                "chunks": [],
                "reason": "NO_AUTHORIZED_CONTENT",
            }

        verified_chunks = []

        for chunk in chunks:

            chunk_id = str(
                chunk.get("chunk_id", "")
            )

            metadata = chunk.get("metadata") or {}

            if chunk_id not in authorized_chunk_ids:
                return {
                    "allowed": False,
                    "chunks": [],
                    "reason": "UNAUTHORIZED_CHUNK",
                }

            if metadata.get("status") != "active":
                return {
                    "allowed": False,
                    "chunks": [],
                    "reason": "INACTIVE_CHUNK",
                }

            if not chunk.get("text", "").strip():
                continue

            verified_chunks.append(chunk)

        return {
            "allowed": True,
            "chunks": verified_chunks,
            "reason": None,
        }