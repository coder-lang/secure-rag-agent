import os
from urllib.parse import urlparse


def _int_env(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


class Settings:
    """Environment-backed configuration, validated before serving traffic."""

    APP_NAME = os.getenv("APP_NAME", "Secure RAG Chatbot")
    APP_ENV = os.getenv("APP_ENV", "production").lower()

    AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY")
    AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT")
    AZURE_OPENAI_API_VERSION = os.getenv("AZURE_OPENAI_API_VERSION")
    AZURE_OPENAI_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT")
    AZURE_OPENAI_EMBEDDING_DEPLOYMENT = os.getenv(
        "AZURE_OPENAI_EMBEDDING_DEPLOYMENT"
    )

    CHROMA_HOST = os.getenv("CHROMA_HOST", "chromadb")
    CHROMA_PORT = _int_env("CHROMA_PORT", 8000)
    CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "rag_documents_v1")

    DATABASE_URL = os.getenv("DATABASE_URL")
    ENTRA_TENANT_ID = os.getenv("ENTRA_TENANT_ID")
    ENTRA_API_AUDIENCE = os.getenv("ENTRA_API_AUDIENCE")
    ENTRA_REQUIRED_SCOPE = os.getenv("ENTRA_REQUIRED_SCOPE", "access_as_user")
    AUTH_PROVIDER = os.getenv("AUTH_PROVIDER", "custom").lower()
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")
    JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES = _int_env("ACCESS_TOKEN_EXPIRE_MINUTES", 15)
    REFRESH_TOKEN_EXPIRE_DAYS = _int_env("REFRESH_TOKEN_EXPIRE_DAYS", 7)
    INITIAL_ADMIN_USERNAME = os.getenv("INITIAL_ADMIN_USERNAME", "")
    INITIAL_ADMIN_PASSWORD = os.getenv("INITIAL_ADMIN_PASSWORD", "")
    ENABLE_NEMO_GUARDRAILS = os.getenv(
        "ENABLE_NEMO_GUARDRAILS", "false"
    ).lower() == "true"

    OTEL_SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "secure-rag-chatbot")
    OTEL_EXPORTER_OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    OTEL_TRACES_CONSOLE = os.getenv("OTEL_TRACES_CONSOLE", "false").lower() == "true"

    LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY")
    LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY")
    LANGFUSE_HOST = os.getenv("LANGFUSE_HOST")

    PDF_STORAGE_PATH = os.getenv("PDF_STORAGE_PATH", "/app/data/pdfs")
    MAX_UPLOAD_BYTES = _int_env("MAX_UPLOAD_BYTES", 25 * 1024 * 1024)
    MAX_PDF_PAGES = _int_env("MAX_PDF_PAGES", 2000)

    def validate(self) -> None:
        if self.AUTH_PROVIDER not in {"entra", "custom"}:
            raise ValueError("AUTH_PROVIDER must be 'entra' or 'custom'")
        required = {
            "DATABASE_URL": self.DATABASE_URL,
            "AZURE_OPENAI_API_KEY": self.AZURE_OPENAI_API_KEY,
            "AZURE_OPENAI_ENDPOINT": self.AZURE_OPENAI_ENDPOINT,
            "AZURE_OPENAI_API_VERSION": self.AZURE_OPENAI_API_VERSION,
            "AZURE_OPENAI_DEPLOYMENT": self.AZURE_OPENAI_DEPLOYMENT,
            "AZURE_OPENAI_EMBEDDING_DEPLOYMENT": self.AZURE_OPENAI_EMBEDDING_DEPLOYMENT,
        }
        if self.AUTH_PROVIDER == "entra":
            required.update({
                "ENTRA_TENANT_ID": self.ENTRA_TENANT_ID,
                "ENTRA_API_AUDIENCE": self.ENTRA_API_AUDIENCE,
            })
        else:
            required["JWT_SECRET_KEY"] = self.JWT_SECRET_KEY
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError("Missing required environment variables: " + ", ".join(missing))

        parsed = urlparse(self.DATABASE_URL)
        if parsed.scheme not in {"postgresql", "postgresql+psycopg"}:
            raise ValueError("DATABASE_URL must use PostgreSQL with the psycopg driver")

        if bool(self.LANGFUSE_PUBLIC_KEY) != bool(self.LANGFUSE_SECRET_KEY):
            raise ValueError("Set both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY, or neither")

        if self.AUTH_PROVIDER == "custom":
            if self.JWT_ALGORITHM != "HS256":
                raise ValueError("JWT_ALGORITHM must be HS256")
            if (len(self.JWT_SECRET_KEY.encode("utf-8")) < 32
                    or len(set(self.JWT_SECRET_KEY)) < 12):
                raise ValueError("JWT_SECRET_KEY must be a high-entropy value of at least 32 bytes")


settings = Settings()
