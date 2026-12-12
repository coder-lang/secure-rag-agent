import chromadb

from app.config import settings


class ChromaClient:
    """Connects to the separate ChromaDB server."""

    def __init__(self):
        self.client = chromadb.HttpClient(
            host=settings.CHROMA_HOST,
            port=settings.CHROMA_PORT
        )

    def get_client(self):
        return self.client

    def check_connection(self) -> bool:
        try:
            self.client.heartbeat()
            return True
        except Exception:
            return False