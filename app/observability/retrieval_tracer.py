from contextlib import contextmanager

from opentelemetry import trace

from app.observability.error_tracker import ErrorTracker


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
            "rag.vector_search",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:

            span.set_attribute(
                "rag.collection",
                collection_name
            )

            span.set_attribute(
                "rag.top_k",
                top_k
            )

            try:
                yield span
            except Exception as exc:
                # Type name only: messages can quote prompts or document text.
                ErrorTracker.record_error(type(exc).__name__, "vector_search")
                raise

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