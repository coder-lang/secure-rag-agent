from uuid import UUID

from app.memory.conversation import Conversation
from app.memory.message import Message, MessageRole


class MemoryService:
    """Coordinates secure conversation memory operations."""

    def __init__(
        self,
        db,
        conversation_repository,
        message_repository,
        history_manager,
        context_summarizer,
        query_rewriter
    ):
        self.db = db
        self.conversation_repository = conversation_repository
        self.message_repository = message_repository
        self.history_manager = history_manager
        self.context_summarizer = context_summarizer
        self.query_rewriter = query_rewriter

    def get_or_create_conversation(
        self,
        user_id: UUID,
        conversation_id: UUID | None = None
    ) -> Conversation:

        if conversation_id is not None:

            conversation = (
                self.conversation_repository.get_owned(
                    conversation_id,
                    user_id
                )
            )

            if conversation is None:
                raise PermissionError(
                    "Conversation not found or access denied"
                )

            return conversation

        conversation = Conversation(
            user_id=user_id
        )

        self.conversation_repository.create(
            conversation
        )

        return conversation

    def prepare_question(
        self,
        conversation: Conversation,
        question: str,
        authorized_chunk_ids: set[str]
    ) -> str:

        messages = self.message_repository.list_recent(
            conversation.conversation_id
        )

        safe_history = self.history_manager.prepare_history(
            messages,
            authorized_chunk_ids
        )

        summary = self.context_summarizer.summarize(
            safe_history
        )

        return self.query_rewriter.rewrite(
            question,
            summary
        )

    def save_turn(
        self,
        conversation: Conversation,
        question: str,
        answer: str,
        source_chunk_ids: list[UUID]
    ) -> None:

        if not question.strip() or not answer.strip():
            raise ValueError(
                "Question and answer cannot be empty"
            )

        user_message = Message(
            conversation_id=conversation.conversation_id,
            role=MessageRole.USER,
            content=question
        )

        assistant_message = Message(
            conversation_id=conversation.conversation_id,
            role=MessageRole.ASSISTANT,
            content=answer,
            source_chunk_ids=source_chunk_ids
        )

        try:
            self.message_repository.create(
                user_message
            )

            self.message_repository.create(
                assistant_message
            )

            self.conversation_repository.touch(
                conversation.conversation_id,
                conversation.user_id
            )

            self.db.commit()

        except Exception:
            self.db.rollback()
            raise