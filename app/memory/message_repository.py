from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.memory.message import Message


class MessageRepository:

    def __init__(self, db: Session):
        self.db = db

    def create(
        self,
        message: Message
    ) -> Message:

        self.db.execute(
            text("""
                INSERT INTO conversation_messages (
                    message_id,
                    conversation_id,
                    role,
                    content,
                    source_chunk_ids,
                    created_at
                )
                VALUES (
                    :message_id,
                    :conversation_id,
                    :role,
                    :content,
                    :source_chunk_ids,
                    :created_at
                )
            """),
            {
                "message_id": message.message_id,
                "conversation_id": message.conversation_id,
                "role": message.role.value,
                "content": message.content,
                "source_chunk_ids": message.source_chunk_ids,
                "created_at": message.created_at
            }
        )

        self.db.flush()

        return message

    def list_recent(
        self,
        conversation_id: UUID,
        limit: int = 10
    ) -> list[Message]:

        if not 1 <= limit <= 100:
            raise ValueError(
                "limit must be between 1 and 100"
            )

        rows = self.db.execute(
            text("""
                SELECT *
                FROM (
                    SELECT *
                    FROM conversation_messages
                    WHERE conversation_id = :conversation_id
                    ORDER BY created_at DESC, message_id DESC
                    LIMIT :limit
                ) recent
                ORDER BY created_at ASC, message_id ASC
            """),
            {
                "conversation_id": conversation_id,
                "limit": limit
            }
        ).mappings().all()

        return [
            Message.model_validate(dict(row))
            for row in rows
        ]