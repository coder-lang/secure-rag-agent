import pymupdf as fitz


class TableExtractor:

    def extract_tables(
        self,
        page: fitz.Page
    ) -> list:
        tables = []

        detected = page.find_tables()

        for table_index, table in enumerate(detected.tables):

            rows = table.extract()

            if not rows:
                continue

            normalized_rows = [
                [
                    "" if cell is None else str(cell)
                    for cell in row
                ]
                for row in rows
            ]

            headers = []

            if table.header is not None:
                headers = [
                    "" if value is None else str(value)
                    for value in table.header.names
                ]

            if not headers:
                headers = normalized_rows[0]
                normalized_rows = normalized_rows[1:]

            tables.append({
                "table_index": table_index,
                "column_headers": headers,
                "rows": normalized_rows,
                "bounding_box": tuple(table.bbox),
                "row_count": len(normalized_rows),
                "column_count": len(headers)
            })

        return tables
