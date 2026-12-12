from app.ingestion.semantic_chunker import SemanticChunker


class HierarchicalChunker:

    def __init__(
        self,
        chunk_size: int = 500
    ):

        self.semantic_chunker = SemanticChunker(
            chunk_size=chunk_size
        )

    def chunk_sections(
        self,
        sections: list[dict]
    ) -> list:
        results = []

        for section_index, section in enumerate(sections):

            heading = section.get(
                "heading",
                "Untitled Section"
            )

            text = section.get("text", "")

            page_number = section.get("page_number")

            chunks = self.semantic_chunker.split(text)

            for chunk_index, chunk_text in enumerate(chunks):

                results.append({
                    "parent_section_id": section_index,
                    "heading": heading,
                    "page_number": page_number,
                    "chunk_index": chunk_index,
                    "text": chunk_text
                })

        return results