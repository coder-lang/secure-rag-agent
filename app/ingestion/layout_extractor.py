import pymupdf as fitz


class LayoutExtractor:

    def extract_layout(
        self,
        page: fitz.Page
    ) -> list[dict]:

        blocks = page.get_text(
            "blocks",
            sort=True
        )

        elements = []

        for block in blocks:

            x0, y0, x1, y1, text, block_number, block_type = (
                block[:7]
            )

            if block_type != 0:
                continuet = text.strip()

            if not text:
                continue

            elements.append({
                "text": text,
                "reading_order": len(elements),
                "bounding_box": {
                    "x0": x0,
                    "y0": y0,
                    "x1": x1,
                    "y1": y1
                },
                "element_type": "paragraph"
            })

        return elements
