from contextlib import contextmanager

from opentelemetry import trace


class RetrievalTracer:
    """Traces vector retrieval operations."""

    def __init__(self):
        self.tracer = trace.get_tracer(
            "secure_rag.retrieval"
        )

    @contextmanager
    def trace_search(
        self,
        collection_name: str,
        top_k: int,
    ):

        with self.tracer.start_as_current_span(
            "rag.vector_search"
        ) as span:

            span.set_attribute(
                "rag.collection",
                collection_name
            )

            span.set_attribute(
                "rag.top_k",
                top_k
            )

            yield span

    @staticmethod
    def record_results(
        span,
        retrieved_count: int,
        authorized_count: int,
    ):

        span.set_attribute(
            "rag.retrieved_count",
            retrieved_count
        )

        span.set_attribute(
            "rag.authorized_count",
            authorized_count
        )