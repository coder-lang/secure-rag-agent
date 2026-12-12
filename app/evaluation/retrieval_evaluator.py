class RetrievalEvaluator:
    """Evaluates retrieval precision, recall and hit rate."""

    @staticmethod
    def evaluate(
        retrieved_chunk_ids: list[str],
        relevant_chunk_ids: list[str]
    ) -> dict:

        retrieved = list(dict.fromkeys(retrieved_chunk_ids))
        relevant = set(relevant_chunk_ids)

        if not relevant:
            raise ValueError(
                "Evaluation requires at least one relevant chunk"
            )

        retrieved_set = set(retrieved)

        true_positives = len(
            retrieved_set.intersection(relevant)
        )

        precision = (
            true_positives / len(retrieved)
            if retrieved else 0.0
        )

        recall = true_positives / len(relevant)

        hit_rate = 1.0 if true_positives > 0 else 0.0

        return {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "hit_rate": hit_rate,
            "retrieved_count": len(retrieved),
            "relevant_count": len(relevant),
        }