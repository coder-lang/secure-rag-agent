from app.ingestion.text_chunker import TextChunker


class SemanticChunker:
    """
    Groups paragraph boundaries using a token budget.

    This is structure-aware grouping, not embedding-based
    semantic similarity chunking.
    """

    def __init__(
        self,
        chunk_size: int = 500
    ):

        self.text_chunker = TextChunker(
            chunk_size=chunk_size,
            chunk_overlap=0
        )

        self.chunk_size = chunk_size

    def split(self, text: str) -> list[str]:
        paragraphs = [
            paragraph.strip()
            for paragraph in text.split("\n\n")
            if paragraph.strip()
        ]

        chunks = []
        current = []

        for paragraph in paragraphs:

            candidate = "\n\n".join(
                current + [paragraph]
            )

            token_count = len(
                self.text_chunker.encoding.encode(candidate)
            )

            if token_count <= self.chunk_size:
                current.append(paragraph)
                continue

            if current:
                chunks.append("\n\n".join(current))
                current = []

            paragraph_chunks = self.text_chunker.split(
                paragraph
            )

            if len(paragraph_chunks) > 1:
                chunks.extend(paragraph_chunks[:-1])

            if paragraph_chunks:
                current = [paragraph_chunks[-1]]

        if current:
            chunks.append("\n\n".join(current))

        return chunks