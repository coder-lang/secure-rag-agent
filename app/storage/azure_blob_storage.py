# from uuid import UUID

# from azure.core.exceptions import (
#     ResourceExistsError,
#     ResourceNotFoundError
# )

# from azure.storage.blob import BlobServiceClient


# class AzureBlobPDFStorage:
#     """Manages original PDF files in Azure Blob Storage."""

#     def __init__(
#         self,
#         connection_string: str,
#         container_name: str
#     ):

#         self.blob_service_client = (
#             BlobServiceClient.from_connection_string(
#                 connection_string
#             )
#         )

#         self.container_client = (
#             self.blob_service_client.get_container_client(
#                 container_name
#             )
#         )

#     def _get_blob_name(
#         self,
#         document_id: UUID,
#         version_id: UUID
#     ) -> str:

#         return (
#             f"{document_id}/"
#             f"{version_id}.pdf"
#         )

#     def upload_pdf(
#         self,
#         document_id: UUID,
#         version_id: UUID,
#         file_content: bytes
#     ) -> str:

#         if not file_content.startswith(b"%PDF-"):
#             raise ValueError(
#                 "Invalid PDF file signature"
#             )

#         blob_name = self._get_blob_name(
#             document_id,
#             version_id
#         )

#         blob_client = (
#             self.container_client.get_blob_client(
#                 blob_name
#             )
#         )

#         try:
#             blob_client.upload_blob(
#                 file_content,
#                 overwrite=False,
#                 content_type="application/pdf"
#             )

#         except ResourceExistsError as exc:
#             raise FileExistsError(
#                 "This PDF version already exists"
#             ) from exc

#         return blob_name

#     def download_pdf(
#         self,
#         document_id: UUID,
#         version_id: UUID
#     ) -> bytes:

#         blob_name = self._get_blob_name(
#             document_id,
#             version_id
#         )

#         blob_client = (
#             self.container_client.get_blob_client(
#                 blob_name
#             )
#         )

#         try:
#             return (
#                 blob_client.download_blob()
#                 .readall()
#             )

#         except ResourceNotFoundError as exc:
#             raise FileNotFoundError(
#                 "PDF file not found"
#             ) from exc

#     def delete_pdf(
#         self,
#         document_id: UUID,
#         version_id: UUID
#     ) -> bool:

#         blob_name = self._get_blob_name(
#             document_id,
#             version_id
#         )

#         blob_client = (
#             self.container_client.get_blob_client(
#                 blob_name
#             )
#         )

#         try:
#             blob_client.delete_blob()
#             return True

#         except ResourceNotFoundError:
#             return False

#     def pdf_exists(
#         self,
#         document_id: UUID,
#         version_id: UUID
#     ) -> bool:

#         blob_name = self._get_blob_name(
#             document_id,
#             version_id
#         )

#         blob_client = (
#             self.container_client.get_blob_client(
#                 blob_name
#             )
#         )

#         return blob_client.exists()