from contextlib import contextmanager

from opentelemetry import trace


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
            operation
        ) as span:

            span.set_attribute(
                "rag.request_id",
                request_id
            )

            span.set_attribute(
                "rag.operation",
                operation
            )

            yield span