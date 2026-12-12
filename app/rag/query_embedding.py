from app.ingestion.embedding_generator import EmbeddingGenerator


class QueryEmbedding:
    """Generates embeddings for user questions."""

    def __init__(
        self,
        embedding_generator: EmbeddingGenerator
    ):
        self.embedding_generator = embedding_generator

    def generate(self, question: str) -> list[float]:

        if not question or not question.strip():
            raise ValueError(
                "Question cannot be empty"
            )

        embeddings = self.embedding_generator.generate(
            [question.strip()]
        )

        if not embeddings:
            raise RuntimeError(
                "Embedding generation returned no results"
            )

        return embeddings[0]