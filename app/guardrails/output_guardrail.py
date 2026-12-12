class OutputGuardrail:
    """Validates LLM responses before delivery."""

    def __init__(
        self,
        nemo_client,
        pii_guardrail,
    ):
        self.nemo_client = nemo_client
        self.pii_guardrail = pii_guardrail

    async def validate(self, answer: str) -> dict:

        if not answer or not answer.strip():
            return {
                "allowed": False,
                "reason": "EMPTY_ANSWER",
            }

        pii = self.pii_guardrail.detect(answer)

        if pii["contains_pii"]:
            return {
                "allowed": False,
                "reason": "PII_IN_OUTPUT",
            }

        return await self.nemo_client.check_output(
            answer
        )