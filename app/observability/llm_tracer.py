from contextlib import contextmanager

from opentelemetry import trace

from app.observability.error_tracker import ErrorTracker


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
        name: str = "llm.generate",
        observation_type: str = "generation",
    ):

        with self.tracer.start_as_current_span(
            name,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:

            # Attributes Langfuse maps to model, type and cost.
            span.set_attribute("langfuse.observation.type", observation_type)
            span.set_attribute("gen_ai.request.model", deployment)
            span.set_attribute(
                "llm.deployment",
                deployment
            )

            try:
                yield span
            except Exception as exc:
                # Type name only: messages can quote prompts or document text.
                ErrorTracker.record_error(type(exc).__name__, name)
                raise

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

        span.set_attribute("gen_ai.usage.input_tokens", prompt_tokens)
        span.set_attribute("gen_ai.usage.output_tokens", completion_tokens)
