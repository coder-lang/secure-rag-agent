from collections import defaultdict, deque


class ChunkComparator:
    """Compares chunks using content hashes and embedding schemas."""

    @staticmethod
    def compare(
        old_chunks: list[dict],
        new_chunks: list[dict]
    ) -> dict:

        old_lookup = defaultdict(deque)

        for chunk in old_chunks:

            key = (
                chunk["content_hash"],
                chunk["embedding_schema_id"]
            )

            old_lookup[key].append(chunk)

        unchanged = []
        added = []

        for chunk in new_chunks:

            key = (
                chunk["content_hash"],
                chunk["embedding_schema_id"]
            )

            if old_lookup[key]:

                existing = old_lookup[key].popleft()

                unchanged.append({
                    "old_chunk": existing,
                    "new_chunk": chunk
                })

            else:
                added.append(chunk)

        removed = []

        for remaining_chunks in old_lookup.values():
            removed.extend(remaining_chunks)

        return {
            "unchanged": unchanged,
            "added": added,
            "removed": removed
        }