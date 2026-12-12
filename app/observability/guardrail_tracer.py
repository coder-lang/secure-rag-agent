from contextlib import contextmanager

from opentelemetry import trace


class GuardrailTracer:
    """Traces guardrail checks without exposing sensitive text."""

    def __init__(self):
        self.tracer = trace.get_tracer(
            "secure_rag.guardrails"
        )

    @contextmanager
    def trace_guardrail(
        self,
        guardrail_name: str,
    ):

        with self.tracer.start_as_current_span(
            "guardrail.check"
        ) as span:

            span.set_attribute(
                "guardrail.name",
                guardrail_name
            )

            yield span

    @staticmethod
    def record_decision(
        span,
        allowed: bool,
        reason_code: str | None = None,
    ):

        span.set_attribute(
            "guardrail.allowed",
            allowed
        )

        if reason_code:
            span.set_attribute(
                "guardrail.reason_code",
                reason_code
            )