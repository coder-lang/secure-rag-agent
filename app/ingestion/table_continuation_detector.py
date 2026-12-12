class TableContinuationDetector:

    @staticmethod
    def _normalize_headers(headers: list[str]) -> list[str]:
        return [
            " ".join(header.lower().split())
            for header in headers
        ]

    def is_continuation(
        self,
        previous_table: dict,
        current_table: dict
    ) -> bool:

        previous_headers = self._normalize_headers(
            previous_table.get("column_headers", [])
        )

        current_headers = self._normalize_headers(
            current_table.get("column_headers", [])
        )

        if not previous_headers or not current_headers:
            return False

        return previous_headers == current_headers