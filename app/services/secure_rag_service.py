from uuid import UUID

from fastapi.concurrency import run_in_threadpool

from app.memory.conversation import Conversation
from app.memory.memory_service import MemoryService

from app.rag.retriever import Retriever
from app.rag.context_builder import ContextBuilder
from app.rag.answer_generator import AnswerGenerator
from app.rag.citation_builder import CitationBuilder

from app.guardrails.input_guardrail import InputGuardrail
from app.guardrails.output_guardrail import OutputGuardrail
from app.guardrails.retrieval_guardrail import RetrievalGuardrail

from app.observability.request_tracer import RequestTracer


class SecureRAGService:
    """
    Coordinates secure conversational RAG requests.

    Does not directly implement:
    - Authentication
    - Authorization rules
    - Vector search algorithms
    - Embedding generation
    - LLM generation
    - Guardrail detection
    - Database persistence
    """

    def __init__(
        self,
        user_resolver,
        authorization_service,
        memory_service: MemoryService,
        retriever: Retriever,
        context_builder: ContextBuilder,
        answer_generator: AnswerGenerator,
        citation_builder: CitationBuilder,
        input_guardrail: InputGuardrail,
        output_guardrail: OutputGuardrail,
        retrieval_guardrail: RetrievalGuardrail,
        request_tracer: RequestTracer,
    ):

        self.user_resolver = user_resolver

        self.authorization_service = authorization_service

        self.memory_service = memory_service

        self.retriever = retriever

        self.context_builder = context_builder

        self.answer_generator = answer_generator

        self.citation_builder = citation_builder

        self.input_guardrail = input_guardrail

        self.output_guardrail = output_guardrail

        self.retrieval_guardrail = retrieval_guardrail

        self.request_tracer = request_tracer

    async def answer(
        self,
        user_id: UUID,
        question: str,
        conversation_id: UUID | None = None,
        top_k: int = 5,
    ) -> dict:
        """
        Execute one secure conversational RAG request.

        user_id is the canonical internal user ID supplied
        by the authentication layer.
        """

        if not question or not question.strip():
            raise ValueError("Question cannot be empty")

        if not 1 <= top_k <= 20:
            raise ValueError("top_k must be between 1 and 20")

        # ------------------------------------------
        # 1. Resolve verified application user
        # ------------------------------------------

        app_user = await run_in_threadpool(
            self.user_resolver.resolve_internal,
            user_id,
        )

        if app_user is None or not app_user.is_active:
            raise PermissionError(
                "User account is not authorized"
            )

        internal_user_id = app_user.user_id

        # ------------------------------------------
        # 2. Apply input guardrails
        # ------------------------------------------

        input_result = await self.input_guardrail.validate(
            question
        )

        if not input_result["allowed"]:
            return {
                "conversation_id": (
                    str(conversation_id)
                    if conversation_id
                    else None
                ),
                "answer": None,
                "citations": [],
                "status": "blocked",
                "reason": input_result.get("reason"),
            }

        # ------------------------------------------
        # 3. Resolve current authorized scope
        # ------------------------------------------

        authorized_chunk_ids = await run_in_threadpool(
            self.authorization_service.get_authorized_chunk_ids,
            internal_user_id,
        )

        authorized_chunk_ids = set(
            authorized_chunk_ids
        )

        # ------------------------------------------
        # 4. Load or create conversation
        # ------------------------------------------

        conversation = await run_in_threadpool(
            self.memory_service.get_or_create_conversation,
            internal_user_id,
            conversation_id,
        )

        # ------------------------------------------
        # 5. Rewrite follow-up question
        # ------------------------------------------

        rewritten_question = await run_in_threadpool(
            self.memory_service.prepare_question,
            conversation,
            question,
            authorized_chunk_ids,
        )

        # ------------------------------------------
        # 6. Retrieve authorized chunks
        # ------------------------------------------

        if authorized_chunk_ids:

            retrieved_chunks = await run_in_threadpool(
                self.retriever.retrieve,
                rewritten_question,
                sorted(authorized_chunk_ids),
                top_k,
            )

        else:
            retrieved_chunks = []

        # ------------------------------------------
        # 7. Revalidate retrieval against PostgreSQL
        # ------------------------------------------

        current_authorized_ids = await run_in_threadpool(
            self.authorization_service.get_authorized_chunk_ids,
            internal_user_id,
        )

        current_authorized_ids = set(
            current_authorized_ids
        )

        retrieval_result = self.retrieval_guardrail.validate(
            chunks=retrieved_chunks,
            authorized_chunk_ids=current_authorized_ids,
        )

        if not retrieval_result["allowed"]:
            verified_chunks = []
        else:
            verified_chunks = retrieval_result["chunks"]

        # Authoritative verification must also check:
        # active document versions, deletion markers,
        # table provenance, and information-level access.

        verified_chunks = await run_in_threadpool(
            self.authorization_service.verify_retrieved_chunks,
            internal_user_id,
            verified_chunks,
        )

        # ------------------------------------------
        # 8. Build authorized context
        # ------------------------------------------

        context = self.context_builder.build(
            verified_chunks
        )

        # ------------------------------------------
        # 9. Generate grounded answer
        # ------------------------------------------

        response = await run_in_threadpool(
            self.answer_generator.generate,
            rewritten_question,
            context,
        )

        answer_text = response.get("answer") or ""

        # ------------------------------------------
        # 10. Apply output guardrails
        # ------------------------------------------

        output_result = await self.output_guardrail.validate(
            answer_text
        )

        if not output_result["allowed"]:
            return {
                "conversation_id": str(
                    conversation.conversation_id
                ),
                "answer": None,
                "citations": [],
                "status": "blocked",
                "reason": output_result.get("reason"),
            }

        # ------------------------------------------
        # 11. Build source citations
        # ------------------------------------------

        citations = self.citation_builder.build(
            verified_chunks
        )

        source_chunk_ids = [
            UUID(str(chunk["chunk_id"]))
            for chunk in verified_chunks
        ]

        # ------------------------------------------
        # 12. Revalidate before persisting answer
        # ------------------------------------------

        save_allowed = await run_in_threadpool(
            self.authorization_service.verify_source_ids,
            internal_user_id,
            source_chunk_ids,
        )

        if not save_allowed:
            raise PermissionError(
                "Source permissions changed during generation"
            )

        # ------------------------------------------
        # 13. Save conversation turn
        # ------------------------------------------

        await run_in_threadpool(
            self.memory_service.save_turn,
            conversation,
            question,
            answer_text,
            source_chunk_ids,
        )

        # ------------------------------------------
        # 14. Return response
        # ------------------------------------------

        return {
            "conversation_id": str(
                conversation.conversation_id
            ),
            "answer": answer_text,
            "citations": citations,
            "status": "completed",
            "usage": response.get("usage", {}),
        }