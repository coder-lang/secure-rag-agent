import pymupdf as fitz


class PageExtractor:

    def extract_pages(
        self,
        document: fitz.Document
    ) -> list[dict]:

        pages = []

        for page_index in range(document.page_count):

            page = document.load_page(page_index)

            text = page.get_text(
                "text",
                sort=True
            )

            pages.append({
                "page_number": page_index + 1,
                "text": text,
                "width": page.rect.width,
                "height": page.rect.height
            })

        return pages
