from app.config import settings

from langfuse import Langfuse


class LangfuseClient:
    """Manages the Langfuse SDK client."""

    def __init__(self):

        public_key = settings.LANGFUSE_PUBLIC_KEY
        secret_key = settings.LANGFUSE_SECRET_KEY
        host = settings.LANGFUSE_HOST

        if not public_key and not secret_key:
            self.client = None
            return
        if not public_key or not secret_key:
            raise ValueError("Both Langfuse credentials are required")

        self.client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=host,
        )

    def get_client(self) -> Langfuse:
        return self.client

    def flush(self) -> None:
        """Flush buffered telemetry events."""
        if self.client is not None:
            self.client.flush()
