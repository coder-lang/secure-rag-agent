class ParentRetriever:
    """Expands retrieval using only authorized parent context."""

    def __init__(self, parent_store):
        self.parent_store = parent_store

    def retrieve_parent(
        self,
        parent_id: str,
        authorized_chunk_ids: list[str]
    ) -> list[dict]:
        if not parent_id:
            return []

        if not authorized_chunk_ids:
            return []

        authorized_set = set(
            authorized_chunk_ids
        )

        parent_chunks = self.parent_store.get_chunks(
            parent_id=parent_id
        )

        results = []

        for chunk in parent_chunks:

            chunk_id = str(
                chunk.get("chunk_id", "")
            )

            if chunk_id not in authorized_set:
                continue

            if chunk.get("status") != "active":
                continue

            results.append(chunk)

        return results