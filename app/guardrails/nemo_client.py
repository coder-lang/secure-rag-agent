from pathlib import Path

from nemoguardrails import Guardrails, RailsConfig
from nemoguardrails.rails.llm.options import (
    RailStatus,
    RailType,
)


class NemoClient:
    """Runs configured NVIDIA NeMo Guardrails checks."""

    def __init__(self, config_path: str = "nemo_config"):

        path = Path(config_path)

        if not path.is_dir():
            raise FileNotFoundError(
                f"NeMo configuration not found: {config_path}"
            )

        config = RailsConfig.from_path(str(path))

        self.rails = Guardrails(config)

    async def check_input(self, text: str) -> dict:
        """Check a user message against configured input rails."""

        if not text or not text.strip():
            return {
                "allowed": False,
                "content": "",
                "reason": "EMPTY_INPUT",
            }

        result = await self.rails.check_async(
            messages=[
                {
                    "role": "user",
                    "content": text,
                }
            ],
            rail_types=[RailType.INPUT],
        )

        return self._format_result(result)

    async def check_output(self, text: str) -> dict:
        """Check an assistant response against output rails."""

        if not text or not text.strip():
            return {
                "allowed": False,
                "content": "",
                "reason": "EMPTY_OUTPUT",
            }

        result = await self.rails.check_async(
            messages=[
                {
                    "role": "assistant",
                    "content": text,
                }
            ],
            rail_types=[RailType.OUTPUT],
        )

        return self._format_result(result)

    @staticmethod
    def _format_result(result) -> dict:
        """Normalize NeMo's decision."""

        blocked = result.status == RailStatus.BLOCKED

        return {
            "allowed": not blocked,
            "content": result.content,
            "status": result.status.value,
            "reason": result.reason or result.rail,
        }