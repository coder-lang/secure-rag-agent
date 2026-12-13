from dataclasses import dataclass
from typing import Any

from app.config import settings

# Database
from app.metadata_db.postgres_connection import SessionLocal

# ChromaDB
from app.vector_db.chroma_client import ChromaClient
from app.vector_db.collection_manager import CollectionManager
from app.vector_db.vector_search import VectorSearch

# Azure OpenAI
from app.llm.azure_openai_client import AzureOpenAIClient
from app.ingestion.embedding_generator import EmbeddingGenerator

# RAG
from app.rag.query_embedding import QueryEmbedding
from app.rag.retriever import Retriever
from app.rag.context_builder import ContextBuilder
from app.rag.prompt_builder import PromptBuilder
from app.rag.answer_generator import AnswerGenerator
from app.rag.citation_builder import CitationBuilder

# Memory
from app.memory.conversation_repository import ConversationRepository
from app.memory.message_repository import MessageRepository
from app.memory.history_manager import HistoryManager
from app.memory.context_summarizer import ContextSummarizer
from app.memory.query_rewriter import QueryRewriter
from app.memory.memory_service import MemoryService

# Guardrails
from app.guardrails.pii_guardrail import PIIGuardrail
from app.guardrails.prompt_injection_guardrail import (
    PromptInjectionGuardrail,
)
from app.guardrails.input_guardrail import InputGuardrail
from app.guardrails.output_guardrail import OutputGuardrail
from app.guardrails.retrieval_guardrail import RetrievalGuardrail

# Observability
from app.observability.request_tracer import RequestTracer

# Orchestration
from app.services.secure_rag_service import SecureRAGService


@dataclass
class ServiceDependencies:
    """
    Security dependencies supplied by the application.

    These must be implemented before enabling the RAG API.
    """

    user_resolver: Any
    authorization_service: Any


class ServiceContainer:
    """
    Initializes and connects Secure RAG application components.

    Responsibilities:
    - Configure dependencies
    - Connect RAG components
    - Initialize guardrails
    - Create request-scoped services
    - Release resources
    """

    def __init__(
        self,
        dependencies: ServiceDependencies,
    ):

        self._validate_dependencies(dependencies)

        self.dependencies = dependencies

        # --------------------------------------
        # 1. Azure OpenAI
        # --------------------------------------

        self.llm_client = AzureOpenAIClient()

        embedding_deployment = getattr(
            settings,
            "AZURE_OPENAI_EMBEDDING_DEPLOYMENT",
            None,
        )

        if not embedding_deployment:
            raise ValueError(
                "AZURE_OPENAI_EMBEDDING_DEPLOYMENT "
                "must be configured"
            )

        self.embedding_generator = EmbeddingGenerator(
            deployment_name=embedding_deployment,
        )

        # --------------------------------------
        # 2. ChromaDB HTTP Client
        # --------------------------------------

        self.chroma_client = ChromaClient()

        self.collection_manager = CollectionManager(
            client=self.chroma_client.get_client()
        )

        self.collection = (
            self.collection_manager.get_collection(
                settings.CHROMA_COLLECTION
            )
        )

        self.vector_search = VectorSearch(
            collection=self.collection
        )

        # --------------------------------------
        # 3. RAG Components
        # --------------------------------------

        self.query_embedding = QueryEmbedding(
            embedding_generator=self.embedding_generator
        )

        self.retriever = Retriever(
            query_embedding=self.query_embedding,
            vector_search=self.vector_search,
        )

        self.context_builder = ContextBuilder()

        self.prompt_builder = PromptBuilder()

        self.answer_generator = AnswerGenerator(
            llm_client=self.llm_client,
            prompt_builder=self.prompt_builder,
        )

        self.citation_builder = CitationBuilder()

        # --------------------------------------
        # 4. NVIDIA NeMo Guardrails
        # --------------------------------------

        if settings.ENABLE_NEMO_GUARDRAILS:
            from app.guardrails.nemo_client import NemoClient

            self.nemo_client = NemoClient(config_path="nemo_config")
        else:
            self.nemo_client = _BuiltinRails()

        self.pii_guardrail = PIIGuardrail()

        self.prompt_injection_guardrail = (
            PromptInjectionGuardrail()
        )

        self.input_guardrail = InputGuardrail(
            nemo_client=self.nemo_client,
            pii_guardrail=self.pii_guardrail,
            prompt_injection_guardrail=(
                self.prompt_injection_guardrail
            ),
        )

        self.output_guardrail = OutputGuardrail(
            nemo_client=self.nemo_client,
            pii_guardrail=self.pii_guardrail,
        )

        self.retrieval_guardrail = RetrievalGuardrail()

        # --------------------------------------
        # 5. Observability
        # --------------------------------------

        self.request_tracer = RequestTracer()

    @staticmethod
    def _validate_dependencies(
        dependencies: ServiceDependencies,
    ) -> None:
        """
        Prevent startup with missing authorization services.
        """

        if dependencies.user_resolver is None:
            raise ValueError(
                "User resolver is required"
            )

        if dependencies.authorization_service is None:
            raise ValueError(
                "Authorization service is required"
            )

        required_user_methods = [
            "resolve_internal",
        ]

        required_auth_methods = [
            "get_authorized_chunk_ids",
            "verify_retrieved_chunks",
            "verify_source_ids",
        ]

        for method in required_user_methods:
            if not callable(
                getattr(
                    dependencies.user_resolver,
                    method,
                    None,
                )
            ):
                raise TypeError(
                    f"User resolver must implement {method}()"
                )

        for method in required_auth_methods:
            if not callable(
                getattr(
                    dependencies.authorization_service,
                    method,
                    None,
                )
            ):
                raise TypeError(
                    "Authorization service must implement "
                    f"{method}()"
                )

    def create_rag_service(self):
        """
        Create one RAG service with its own database session.

        Returns:
            (service, database_session)
        """

        db = SessionLocal()

        try:
            # ----------------------------------
            # Conversation repositories
            # ----------------------------------

            conversation_repository = (
                ConversationRepository(db)
            )

            message_repository = MessageRepository(db)

            # ----------------------------------
            # Conversation memory
            # ----------------------------------

            history_manager = HistoryManager(
                max_messages=10
            )

            context_summarizer = ContextSummarizer(
                llm_client=self.llm_client
            )

            query_rewriter = QueryRewriter(
                llm_client=self.llm_client
            )

            memory_service = MemoryService(
                db=db,
                conversation_repository=(
                    conversation_repository
                ),
                message_repository=message_repository,
                history_manager=history_manager,
                context_summarizer=context_summarizer,
                query_rewriter=query_rewriter,
            )

            # ----------------------------------
            # Secure RAG orchestration
            # ----------------------------------

            rag_service = SecureRAGService(
                user_resolver=(
                    self.dependencies.user_resolver
                ),
                authorization_service=(
                    self.dependencies.authorization_service
                ),
                memory_service=memory_service,
                retriever=self.retriever,
                context_builder=self.context_builder,
                answer_generator=self.answer_generator,
                citation_builder=self.citation_builder,
                input_guardrail=self.input_guardrail,
                output_guardrail=self.output_guardrail,
                retrieval_guardrail=(
                    self.retrieval_guardrail
                ),
                request_tracer=self.request_tracer,
            )

            return rag_service, db

        except Exception:
            db.close()
            raise

    @staticmethod
    def close_session(db) -> None:
        """Close a request's PostgreSQL session."""

        db.close()


class _BuiltinRails:
    """No external model call; Python input/output checks still run first."""

    async def check_input(self, text: str) -> dict:
        return {"allowed": bool(text and text.strip()), "content": text}

    async def check_output(self, text: str) -> dict:
        return {"allowed": bool(text and text.strip()), "content": text}
