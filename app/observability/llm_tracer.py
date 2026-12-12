from contextlib import contextmanager

from opentelemetry import trace


class LLMTracer:
    """Traces LLM calls without recording prompt content."""

    def __init__(self):
        self.tracer = trace.get_tracer(
            "secure_rag.llm"
        )

    @contextmanager
    def trace_generation(
        self,
        deployment: str,
    ):

        with self.tracer.start_as_current_span(
            "llm.generate"
        ) as span:

            span.set_attribute(
                "llm.deployment",
                deployment
            )

            yield span

    @staticmethod
    def record_usage(
        span,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
    ):

        span.set_attribute(
            "llm.prompt_tokens",
            prompt_tokens
        )

        span.set_attribute(
            "llm.completion_tokens",
            completion_tokens
        )

        span.set_attribute(
            "llm.total_tokens",
            total_tokens
        )
