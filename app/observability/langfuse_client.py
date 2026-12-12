import os

from langfuse import Langfuse


class LangfuseClient:
    """Manages the Langfuse SDK client."""

    def __init__(self):

        public_key = os.getenv(
            "LANGFUSE_PUBLIC_KEY"
        )

        secret_key = os.getenv(
            "LANGFUSE_SECRET_KEY"
        )

        host = os.getenv(
            "LANGFUSE_HOST"
        )

        if not public_key or not secret_key:
            raise ValueError(
                "Langfuse credentials are required"
            )

        self.client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=host,
        )

    def get_client(self) -> Langfuse:
        return self.client

    def flush(self) -> None:
        """Flush buffered telemetry events."""
        self.client.flush()