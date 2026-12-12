from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode


class ErrorTracker:
    """Records sanitized errors in the active trace."""

    @staticmethod
    def record_error(
        error_code: str,
        component: str,
    ) -> None:

        span = trace.get_current_span()

        span.set_attribute(
            "error.code",
            error_code
        )

        span.set_attribute(
            "error.component",
            component
        )

        span.set_status(
            Status(
                StatusCode.ERROR,
                description=error_code
            )
        )