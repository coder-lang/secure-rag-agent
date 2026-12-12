from decimal import Decimal, InvalidOperation


class TableAggregator:
    """Performs numerical aggregation over authorized table rows."""

    @staticmethod
    def _to_decimal(value) -> Decimal:

        if value is None:
            raise ValueError(
                "Numeric value cannot be None"
            )

        normalized = str(value).strip().replace(
            ",",
            ""
        )

        try:
            number = Decimal(normalized)

            if not number.is_finite():
                raise ValueError(
                    "Non-finite numeric value"
                )

            return number

        except InvalidOperation as exc:
            raise ValueError(
                f"Invalid numeric value: {value}"
            ) from exc

    def sum_column(
        self,
        rows: list[dict],
        column_name: str
    ) -> Decimal:

        total = Decimal("0")

        for row in rows:

            if column_name not in row:
                raise ValueError(
                    f"Missing column: {column_name}"
                )

            total += self._to_decimal(
                row[column_name]
            )

        return total

    def average_column(
        self,
        rows: list[dict],
        column_name: str
    ) -> Decimal:

        if not rows:
            raise ValueError(
                "Cannot calculate average of empty rows"
            )

        total = self.sum_column(
            rows=rows,
            column_name=column_name
        )

        return total / Decimal(len(rows))

    def count_rows(
        self,
        rows: list[dict]
    ) -> int:

        return len(rows)