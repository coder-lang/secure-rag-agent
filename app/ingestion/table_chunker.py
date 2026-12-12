import tiktoken


class TableChunker:

    def __init__(
        self,
        max_tokens: int = 500,
        encoding_name: str = "cl100k_base"
    ):

        if max_tokens <= 0:
            raise ValueError("max_tokens must be positive")

        self.max_tokens = max_tokens

        self.encoding = tiktoken.get_encoding(
            encoding_name
        )

    def _token_count(self, text: str) -> int:
        return len(self.encoding.encode(text))

    def chunk_table(
        self,
        title: str,
        headers: list[str],
        rows: list[list[str]]
    ) -> list[str]:
        prefix = (
            f"Table: {title}\n"
            f"Columns: {' | '.join(headers)}\n"
        )

        if self._token_count(prefix) > self.max_tokens:
            raise ValueError(
                "Table title and headers exceed token budget"
            )

        chunks = []
        current_rows = []

        for row in rows:

            row_text = " | ".join(
                str(value) for value in row
            )

            candidate_rows = current_rows + [row_text]

            candidate = (
                prefix + "\n".join(candidate_rows)
            )

            if self._token_count(candidate) <= self.max_tokens:
                current_rows.append(row_text)
                continue

            if current_rows:
                chunks.append(
                    prefix + "\n".join(current_rows)
                )

            single_row_chunk = prefix + row_text

            if self._token_count(single_row_chunk) > self.max_tokens:
                raise ValueError(
                    "A table row exceeds the token budget. "
                    "Use a large-row handling strategy."
                )

            current_rows = [row_text]

        if current_rows:
            chunks.append(
                prefix + "\n".join(current_rows)
            )

        return chunks