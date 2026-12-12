import tiktoken


class TextChunker:

    def __init__(
        self,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        encoding_name: str = "cl100k_base"
    ):

        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")

        if not 0 <= chunk_overlap < chunk_size:
            raise ValueError(
                "chunk_overlap must be smaller than chunk_size"
            )

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

        self.encoding = tiktoken.get_encoding(
            encoding_name
        )

    def split(self, text: str) -> list:
        tokens = self.encoding.encode(text)

        chunks = []

        step = self.chunk_size - self.chunk_overlap

        for start in range(0, len(tokens), step):

            end = start + self.chunk_size

            chunk_tokens = tokens[start:end]

            if not chunk_tokens:
                break

            chunks.append(
                self.encoding.decode(chunk_tokens)
            )

            if end >= len(tokens):
                break

        return chunks