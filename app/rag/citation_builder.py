class CitationBuilder:
    """Builds source references from verified chunks."""

    def build(
        self,
        chunks: list[dict]
    ) -> list:
        citations = []
        seen = set()

        for chunk in chunks:

            metadata = chunk.get("metadata") or {}

            chunk_id = str(
                chunk.get("chunk_id", "")
            )

            document_id = metadata.get(
                "document_id"
            )

            page_number = metadata.get(
                "page_number"
            )

            if (
                not chunk_id
                or not document_id
                or page_number is None
            ):
                continue

            if chunk_id in seen:
                continue

            seen.add(chunk_id)

            citations.append({
                "chunk_id": chunk_id,
                "document_id": document_id,
                "version_id": metadata.get(
                    "version_id"
                ),
                "page_number": page_number,
                "section_heading": metadata.get(
                    "section_heading"
                )
            })

        return citations