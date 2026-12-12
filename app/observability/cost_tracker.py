from decimal import Decimal


class CostTracker:
    """Estimates LLM cost using configured token rates."""

    def __init__(
        self,
        input_cost_per_million: Decimal,
        output_cost_per_million: Decimal,
    ):

        if input_cost_per_million < 0:
            raise ValueError(
                "Input token rate cannot be negative"
            )

        if output_cost_per_million < 0:
            raise ValueError(
                "Output token rate cannot be negative"
            )

        self.input_rate = input_cost_per_million
        self.output_rate = output_cost_per_million

    def calculate(
        self,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> Decimal:

        if prompt_tokens < 0 or completion_tokens < 0:
            raise ValueError(
                "Token counts cannot be negative"
            )

        input_cost = (
            Decimal(prompt_tokens)
            / Decimal("1000000")
            * self.input_rate
        )

        output_cost = (
            Decimal(completion_tokens)
            / Decimal("1000000")
            * self.output_rate
        )

        return input_cost + output_cost