from contextlib import contextmanager

from opentelemetry import trace

from app.observability.error_tracker import ErrorTracker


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
            f"guardrail.{guardrail_name}",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:

            span.set_attribute(
                "guardrail.name",
                guardrail_name
            )

            try:
                yield span
            except Exception as exc:
                # Type name only: messages can quote prompts or document text.
                ErrorTracker.record_error(type(exc).__name__, "guardrail")
                raise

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