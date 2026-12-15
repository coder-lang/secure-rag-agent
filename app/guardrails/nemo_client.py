import logging
import os
from pathlib import Path

from app.config import settings
from app.observability.error_tracker import ErrorTracker
from app.observability.guardrail_tracer import GuardrailTracer

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).resolve().parents[2] / "nemo_config"


class NemoClient:
    """Runs the configured NVIDIA NeMo Guardrails input and output rails.

    Fails closed: startup raises if the rails cannot be built, and a check that
    cannot complete blocks the message.
    """

    def __init__(self, config_path: str | Path = CONFIG_DIR):

        path = Path(config_path)

        if not path.is_dir():
            raise FileNotFoundError(
                f"NeMo configuration not found: {config_path}"
            )

        # NeMo reports usage statistics to NVIDIA unless told otherwise.
        os.environ["NEMO_GUARDRAILS_NO_USAGE_STATS"] = "1"

        try:
            # LLMRails executes Colang flows; the newer default engine does not.
            from nemoguardrails import LLMRails, RailsConfig
            from nemoguardrails.rails.llm.options import (
                RailStatus,
                RailType,
            )
        except ImportError as exc:
            raise RuntimeError(
                "ENABLE_NEMO_GUARDRAILS is true but nemoguardrails is not installed"
            ) from exc

        config = RailsConfig.from_path(str(path))

        if not config.rails.input.flows or not config.rails.output.flows:
            raise RuntimeError("NeMo input and output rails must both be configured")

        for model in config.models:
            if model.type == "main":
                model.model = settings.AZURE_OPENAI_DEPLOYMENT
                model.parameters.update({
                    "azure_endpoint": settings.AZURE_OPENAI_ENDPOINT,
                    "azure_deployment": settings.AZURE_OPENAI_DEPLOYMENT,
                    "api_version": settings.AZURE_OPENAI_API_VERSION,
                    "api_key": settings.AZURE_OPENAI_API_KEY,
                })

        self.rails = LLMRails(config)
        self.rail_status = RailStatus
        self.rail_type = RailType
        self.tracer = GuardrailTracer()

    async def check_input(self, text: str) -> dict:
        """Check a user message against configured input rails."""

        if not text or not text.strip():
            return {
                "allowed": False,
                "content": "",
                "reason": "EMPTY_INPUT",
            }

        return await self._check(
            "user", text, self.rail_type.INPUT, "nemo_input", "NEMO_INPUT_BLOCKED"
        )

    async def check_output(self, text: str) -> dict:
        """Check an assistant response against output rails."""

        if not text or not text.strip():
            return {
                "allowed": False,
                "content": "",
                "reason": "EMPTY_OUTPUT",
            }

        return await self._check(
            "assistant", text, self.rail_type.OUTPUT, "nemo_output", "NEMO_OUTPUT_BLOCKED"
        )

    async def _check(self, role, text, rail_type, span_name, blocked_reason) -> dict:
        with self.tracer.trace_guardrail(span_name) as span:
            try:
                result = await self.rails.check_async(
                    messages=[{"role": role, "content": text}],
                    rail_types=[rail_type],
                )
                # Only an explicit pass is allowed through.
                allowed = result.status == self.rail_status.PASSED
                reason = None if allowed else blocked_reason
            except Exception as exc:
                # Azure's own content filter rejects some attacks with an error.
                if "content_filter" in str(exc) or "content management policy" in str(exc):
                    reason = "AZURE_CONTENT_FILTER"
                elif getattr(exc, "status", None) == 429:
                    reason = "GUARDRAIL_RATE_LIMITED"
                    ErrorTracker.record_error("RATE_LIMITED", span_name)
                    logger.warning("NeMo %s check was rate limited", span_name)
                else:
                    reason = "GUARDRAIL_UNAVAILABLE"
                    ErrorTracker.record_error(type(exc).__name__, span_name)
                    logger.error("NeMo %s check failed: %s", span_name, type(exc).__name__)
                allowed = False
            self.tracer.record_decision(span, allowed, reason)

        return {
            "allowed": allowed,
            "content": text if allowed else "",
            "reason": reason,
        }
