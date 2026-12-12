import fitz


class PDFExtractor:

    def open_pdf(self, pdf_bytes: bytes):

        if not pdf_bytes.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF signature")

        try:
            document = fitz.open(
                stream=pdf_bytes,
                filetype="pdf"
            )

            if document.needs_pass:
                document.close()
                raise ValueError(
                    "Password-protected PDF is not supported"
                )

            if document.page_count == 0:
                document.close()
                raise ValueError("PDF contains no pages")

            return document

        except (fitz.FileDataError, fitz.EmptyFileError) as exc:
            raise ValueError("Unable to read PDF") from exc