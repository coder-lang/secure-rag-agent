from pathlib import Path
from uuid import UUID


class LocalPDFStorage:
    """Manages original PDF files in local persistent storage."""

    def __init__(self, storage_directory: str):

        self.storage_directory = Path(
            storage_directory
        ).resolve()

        self.storage_directory.mkdir(
            parents=True,
            exist_ok=True
        )

    def _get_file_path(
        self,
        document_id: UUID,
        version_id: UUID
    ) -> Path:

        return (
            self.storage_directory
            / str(document_id)
            / f"{version_id}.pdf"
        )

    def upload_pdf(
        self,
        document_id: UUID,
        version_id: UUID,
        file_content: bytes
    ) -> str:

        if not file_content.startswith(b"%PDF-"):
            raise ValueError(
                "Invalid PDF file signature"
            )

        file_path = self._get_file_path(
            document_id,
            version_id
        )

        file_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        # Exclusive creation prevents accidental overwriting.
        with file_path.open("xb") as file:
            file.write(file_content)

        return str(file_path)

    def download_pdf(
        self,
        document_id: UUID,
        version_id: UUID
    ) -> bytes:

        file_path = self._get_file_path(
            document_id,
            version_id
        )

        if not file_path.is_file():
            raise FileNotFoundError(
                "PDF file not found"
            )

        return file_path.read_bytes()

    def delete_pdf(
        self,
        document_id: UUID,
        version_id: UUID
    ) -> bool:

        file_path = self._get_file_path(
            document_id,
            version_id
        )

        if not file_path.is_file():
            return False

        file_path.unlink()

        return True

    def pdf_exists(
        self,
        document_id: UUID,
        version_id: UUID
    ) -> bool:

        file_path = self._get_file_path(
            document_id,
            version_id
        )

        return file_path.is_file()