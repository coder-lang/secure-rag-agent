from pathlib import Path

class NemoClient:
    """Runs configured NVIDIA NeMo Guardrails checks."""

    def __init__(self, config_path: str = "nemo_config"):

        path = Path(config_path)

        if not path.is_dir():
            raise FileNotFoundError(
                f"NeMo configuration not found: {config_path}"
            )

        try:
            from nemoguardrails import Guardrails, RailsConfig
            from nemoguardrails.rails.llm.options import (
                RailStatus,
                RailType,
            )
        except ImportError as exc:
            raise RuntimeError(
                "Install requirements-extras.txt to enable NeMo Guardrails"
            ) from exc

        config = RailsConfig.from_path(str(path))

        self.rails = Guardrails(config)
        self.rail_status = RailStatus
        self.rail_type = RailType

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
            rail_types=[self.rail_type.INPUT],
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
            rail_types=[self.rail_type.OUTPUT],
        )

        return self._format_result(result)

    def _format_result(self, result) -> dict:
        """Normalize NeMo's decision."""

        blocked = result.status == self.rail_status.BLOCKED

        return {
            "allowed": not blocked,
            "content": result.content,
            "status": result.status.value,
            "reason": result.reason or result.rail,
        }
