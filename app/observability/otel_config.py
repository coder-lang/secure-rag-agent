import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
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
            exporter = OTLPSpanExporter(
                endpoint=endpoint.rstrip("/") + "/v1/traces"
            )
        else:
            exporter = ConsoleSpanExporter()

        provider.add_span_processor(
            BatchSpanProcessor(exporter)
        )

        trace.set_tracer_provider(provider)

    @staticmethod
    def get_tracer(name: str):
        return trace.get_tracer(name)