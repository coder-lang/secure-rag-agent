import os


class Settings:
    # Application
    APP_NAME = os.getenv(
        "APP_NAME",
        "Secure RAG Chatbot"
    )

    APP_ENV = os.getenv(
        "APP_ENV",
        "development"
    )

    # Azure OpenAI
    AZURE_OPENAI_API_KEY = os.getenv(
        "AZURE_OPENAI_API_KEY"
    )

    AZURE_OPENAI_ENDPOINT = os.getenv(
        "AZURE_OPENAI_ENDPOINT"
    )

    AZURE_OPENAI_API_VERSION = os.getenv(
        "AZURE_OPENAI_API_VERSION"
    )

    AZURE_OPENAI_DEPLOYMENT = os.getenv(
        "AZURE_OPENAI_DEPLOYMENT"
    )

    # ChromaDB
    CHROMA_HOST = os.getenv(
        "CHROMA_HOST",
        "chromadb"
    )

    CHROMA_PORT = int(
        os.getenv("CHROMA_PORT", "8000")
    )

    CHROMA_COLLECTION = os.getenv(
        "CHROMA_COLLECTION",
        "rag_documents_v1"
    )

    # PostgreSQL
    DATABASE_URL = os.getenv(
        "DATABASE_URL"
    )


settings = Settings()