class InputGuardrail:
    """Validates user input before RAG processing."""

    def __init__(
        self,
        nemo_client,
        pii_guardrail,
        prompt_injection_guardrail,
    ):
        self.nemo_client = nemo_client
        self.pii_guardrail = pii_guardrail
        self.prompt_injection_guardrail = (
            prompt_injection_guardrail
        )

    async def validate(self, question: str) -> dict:

        if not question or not question.strip():
            return {
                "allowed": False,
                "reason": "EMPTY_QUESTION",
            }

        if len(question) > 10000:
            return {
                "allowed": False,
                "reason": "QUESTION_TOO_LONG",
            }

        injection = self.prompt_injection_guardrail.check(
            question
        )

        if not injection["allowed"]:
            return injection

        pii = self.pii_guardrail.detect(question)

        if pii["contains_pii"]:
            return {
                "allowed": False,
                "reason": "PII_DETECTED",
            }

        return await self.nemo_client.check_input(
            question
        )