class IndexCleanup:
    """Prepares obsolete vector IDs for cleanup."""

    @staticmethod
    def find_obsolete_vectors(
        existing_vector_ids: set[str],
        retained_vector_ids: set[str]
    ) -> list[str]:
        """Find vectors not present in the retained set."""

        obsolete = (
            existing_vector_ids
            - retained_vector_ids
        )

        return sorted(obsolete)

    @staticmethod
    def create_cleanup_batches(
        vector_ids: list[str],
        batch_size: int = 100
    ) -> list[list[str]]:
        if batch_size <= 0:
            raise ValueError(
                "batch_size must be greater than zero"
            )

        return [
            vector_ids[index:index + batch_size]
            for index in range(
                0,
                len(vector_ids),
                batch_size
            )
        ]