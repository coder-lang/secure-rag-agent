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

        faithfulness_score = result["score"]

        unsupported_risk = 1.0 - faithfulness_score

        return {
            "faithfulness_score": faithfulness_score,
            "unsupported_risk": round(
                unsupported_risk,
                4
            ),
            "reason": result["reason"],
        }