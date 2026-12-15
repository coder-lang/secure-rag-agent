class HallucinationEvaluator:
    """
    Estimates unsupported-answer risk using
    the faithfulness evaluation result.
    """

    def __init__(self, faithfulness_evaluator):
        self.faithfulness_evaluator = faithfulness_evaluator

    def evaluate(
        self,
        question: str,
        answer: str,
        context: str
    ) -> dict:

        result = self.faithfulness_evaluator.evaluate(
            question=question,
            answer=answer,
            context=context
        )

        return self.from_faithfulness(result)

    @staticmethod
    def from_faithfulness(result: dict) -> dict:
        """Derive hallucination from a result already computed, so the
        judge is not called twice. Higher unsupported_risk is worse."""

        faithfulness_score = result["score"]

        return {
            "faithfulness_score": faithfulness_score,
            "unsupported_risk": round(1.0 - faithfulness_score, 4),
            "reason": result["reason"],
        }
