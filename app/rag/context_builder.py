class ContextBuilder:
    """Builds a context string from verified RAG chunks."""

    def build(
        self,
        chunks: list[dict],
        max_characters: int = 20000
    ) -> str:

        if max_characters <= 0:
            raise ValueError(
                "max_characters must be positive"
            )

        context_parts = []
        current_length = 0

        for chunk in chunks:

            text = chunk.get("text", "").strip()

            if not text:
                continue

            metadata = chunk.get("metadata") or {}

            document_id = metadata.get(
                "document_id",
                "unknown"
            )

            page_number = metadata.get(
                "page_number",
                "unknown"
            )

            section = metadata.get(
                "section_heading",
                ""
            )

            formatted = (
                f"Document: {document_id}\n"
                f"Page: {page_number}\n"
                f"Section: {section}\n"
                f"Content:\n{text}"
            )

            if current_length + len(formatted) > max_characters:
                break

            context_parts.append(formatted)

            current_length += len(formatted)

        return "\n\n---\n\n".join(context_parts)