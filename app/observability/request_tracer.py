from contextlib import contextmanager

from opentelemetry import trace

from app.observability.error_tracker import ErrorTracker


class RequestTracer:
    """Creates spans for RAG API requests."""

    def __init__(self):
        self.tracer = trace.get_tracer(
            "secure_rag.request"
        )

    @contextmanager
    def trace_request(
        self,
        operation: str,
        request_id: str,
    ):

        with self.tracer.start_as_current_span(
            operation,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:

            span.set_attribute(
                "rag.request_id",
                request_id
            )

            span.set_attribute(
                "rag.operation",
                operation
            )

            try:
                yield span
            except Exception as exc:
                # Type name only: messages can quote prompts or document text.
                ErrorTracker.record_error(type(exc).__name__, operation)
                raise