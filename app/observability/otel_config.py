import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.util.re import parse_env_headers
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SpanExporter,
)

from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)


class OpenTelemetryConfig:
    """Configures OpenTelemetry tracing."""

    @staticmethod
    def configure() -> None:

        resource = Resource.create({
            "service.name": os.getenv(
                "OTEL_SERVICE_NAME",
                "secure-rag-chatbot"
            ),
            "deployment.environment": os.getenv(
                "APP_ENV",
                "development"
            ),
        })

        provider = TracerProvider(
            resource=resource
        )

        endpoint = os.getenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT"
        )

        if endpoint:
            endpoint = endpoint.rstrip("/")
            if not endpoint.endswith("/v1/traces"):
                endpoint += "/v1/traces"
            # "key=value,key2=value2"; values may be URL-encoded. The
            # traces-specific variable takes precedence, as in the OTLP spec.
            headers = parse_env_headers(
                os.getenv("OTEL_EXPORTER_OTLP_TRACES_HEADERS")
                or os.getenv("OTEL_EXPORTER_OTLP_HEADERS", ""),
                liberal=True,
            )
            exporter = OTLPSpanExporter(
                endpoint=endpoint,
                headers=headers or None,
            )
            provider.add_span_processor(
                BatchSpanProcessor(exporter)
            )
        elif os.getenv("OTEL_TRACES_CONSOLE", "false").lower() == "true":
            exporter = ConsoleSpanExporter()
            provider.add_span_processor(BatchSpanProcessor(exporter))

        trace.set_tracer_provider(provider)

    @staticmethod
    def get_tracer(name: str):
        return trace.get_tracer(name)
