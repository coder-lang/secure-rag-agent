from app.memory.message import Message, MessageRole


class HistoryManager:
    """Selects authorized conversation history."""

    def __init__(
        self,
        max_messages: int = 10
    ):
        if max_messages <= 0:
            raise ValueError(
                "max_messages must be positive"
            )

        self.max_messages = max_messages

    def prepare_history(
        self,
        messages: list[Message],
        authorized_chunk_ids: set[str]
    ) -> list[dict]:

        safe_history = []

        for message in messages[-self.max_messages:]:

            if message.role == MessageRole.USER:
                safe_history.append({
                    "role": "user",
                    "content": message.content
                })
                continue

            source_ids = {
                str(chunk_id)
                for chunk_id in message.source_chunk_ids
            }

            # Never reuse assistant responses without provenance.
            if not source_ids:
                continue

            if not source_ids.issubset(
                authorized_chunk_ids
            ):
                continue

            safe_history.append({
                "role": "assistant",
                "content": message.content
            })

        return safe_history