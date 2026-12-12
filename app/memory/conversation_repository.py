from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.memory.conversation import Conversation


class ConversationRepository:

    def __init__(self, db: Session):
        self.db = db

    def create(
        self,
        conversation: Conversation
    ) -> Conversation:

        self.db.execute(
            text("""
                INSERT INTO conversations (
                    conversation_id,
                    user_id,
                    title,
                    is_active,
                    created_at,
                    updated_at
                )
                VALUES (
                    :conversation_id,
                    :user_id,
                    :title,
                    :is_active,
                    :created_at,
                    :updated_at
                )
            """),
            conversation.model_dump()
        )

        self.db.flush()

        return conversation

    def get_owned(
        self,
        conversation_id: UUID,
        user_id: UUID
    ) -> Conversation | None:

        result = self.db.execute(
            text("""
                SELECT *
                FROM conversations
                WHERE conversation_id = :conversation_id
                  AND user_id = :user_id
                  AND is_active = TRUE
            """),
            {
                "conversation_id": conversation_id,
                "user_id": user_id
            }
        ).mappings().one_or_none()

        if result is None:
            return None

        return Conversation.model_validate(dict(result))

    def list_by_user(
        self,
        user_id: UUID
    ) -> list[Conversation]:

        rows = self.db.execute(
            text("""
                SELECT *
                FROM conversations
                WHERE user_id = :user_id
                  AND is_active = TRUE
                ORDER BY updated_at DESC
            """),
            {"user_id": user_id}
        ).mappings().all()

        return [
            Conversation.model_validate(dict(row))
            for row in rows
        ]

    def touch(
        self,
        conversation_id: UUID,
        user_id: UUID
    ) -> None:

        self.db.execute(
            text("""
                UPDATE conversations
                SET updated_at = :updated_at
                WHERE conversation_id = :conversation_id
                  AND user_id = :user_id
                  AND is_active = TRUE
            """),
            {
                "conversation_id": conversation_id,
                "user_id": user_id,
                "updated_at": datetime.now(timezone.utc)
            }
        )