from uuid import UUID, uuid4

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

from app.observability.guardrail_tracer import GuardrailTracer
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

        self.guardrail_tracer = GuardrailTracer()

    def _record_guardrail(self, span, result: dict) -> None:
        reason = result.get("reason")
        # Only fixed reason codes are recorded, never free text.
        if not (isinstance(reason, str) and reason.replace("_", "").isupper()):
            reason = None
        self.guardrail_tracer.record_decision(span, result["allowed"], reason)

    async def answer(
        self,
        user_id: UUID,
        question: str,
        conversation_id: UUID | None = None,
        top_k: int = 5,
    ) -> dict:
        """Run one RAG request inside a "rag.ask" trace span."""

        request_id = str(uuid4())
        with self.request_tracer.trace_request("rag.ask", request_id) as span:
            span.set_attribute("rag.top_k", top_k)
            result = await self._answer(
                request_id, user_id, question, conversation_id, top_k
            )
            span.set_attribute("rag.status", result["status"])
            span.set_attribute("rag.citation_count", len(result["citations"]))
            return result

    async def _answer(
        self,
        request_id: str,
        user_id: UUID,
        question: str,
        conversation_id: UUID | None,
        top_k: int,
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

        def stage(name: str):
            return self.request_tracer.trace_request(name, request_id)

        # ------------------------------------------
        # 1. Resolve verified application user
        # ------------------------------------------

        with stage("rag.authorization.resolve_user"):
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

        with self.guardrail_tracer.trace_guardrail("input") as span:
            input_result = await self.input_guardrail.validate(
                question
            )
            self._record_guardrail(span, input_result)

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

        with stage("rag.authorization.scope") as span:
            authorized_chunk_ids = await run_in_threadpool(
                self.authorization_service.get_authorized_chunk_ids,
                internal_user_id,
            )

            authorized_chunk_ids = set(
                authorized_chunk_ids
            )
            span.set_attribute("rag.authorized_count", len(authorized_chunk_ids))

        # ------------------------------------------
        # 4. Load or create conversation
        # ------------------------------------------

        with stage("rag.memory.load_conversation"):
            conversation = await run_in_threadpool(
                self.memory_service.get_or_create_conversation,
                internal_user_id,
                conversation_id,
            )

        # ------------------------------------------
        # 5. Rewrite follow-up question
        # ------------------------------------------

        with stage("rag.memory.prepare_question"):
            rewritten_question = await run_in_threadpool(
                self.memory_service.prepare_question,
                conversation,
                question,
                authorized_chunk_ids,
            )

        # ------------------------------------------
        # 6. Retrieve authorized chunks
        # ------------------------------------------

        with stage("rag.retrieval") as span:
            if authorized_chunk_ids:

                retrieved_chunks = await run_in_threadpool(
                    self.retriever.retrieve,
                    rewritten_question,
                    sorted(authorized_chunk_ids),
                    top_k,
                )

            else:
                retrieved_chunks = []
            span.set_attribute("rag.retrieved_count", len(retrieved_chunks))

        # ------------------------------------------
        # 7. Revalidate retrieval against PostgreSQL
        # ------------------------------------------

        with stage("rag.authorization.recheck_scope"):
            current_authorized_ids = await run_in_threadpool(
                self.authorization_service.get_authorized_chunk_ids,
                internal_user_id,
            )

            current_authorized_ids = set(
                current_authorized_ids
            )

        with self.guardrail_tracer.trace_guardrail("retrieval") as span:
            retrieval_result = self.retrieval_guardrail.validate(
                chunks=retrieved_chunks,
                authorized_chunk_ids=current_authorized_ids,
            )
            self._record_guardrail(span, retrieval_result)

        if not retrieval_result["allowed"]:
            verified_chunks = []
        else:
            verified_chunks = retrieval_result["chunks"]

        # Authoritative verification must also check:
        # active document versions, deletion markers,
        # table provenance, and information-level access.

        with stage("rag.authorization.verify_chunks") as span:
            verified_chunks = await run_in_threadpool(
                self.authorization_service.verify_retrieved_chunks,
                internal_user_id,
                verified_chunks,
            )
            span.set_attribute("rag.verified_count", len(verified_chunks))

        # ------------------------------------------
        # 8. Build authorized context
        # ------------------------------------------

        context = self.context_builder.build(
            verified_chunks
        )

        # ------------------------------------------
        # 9. Generate grounded answer
        # ------------------------------------------

        with stage("rag.answer"):
            response = await run_in_threadpool(
                self.answer_generator.generate,
                rewritten_question,
                context,
            )

        answer_text = response.get("answer") or ""

        # ------------------------------------------
        # 10. Apply output guardrails
        # ------------------------------------------

        with self.guardrail_tracer.trace_guardrail("output") as span:
            output_result = await self.output_guardrail.validate(
                answer_text
            )
            self._record_guardrail(span, output_result)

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

        with stage("rag.authorization.verify_sources"):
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

        with stage("rag.memory.save_turn"):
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