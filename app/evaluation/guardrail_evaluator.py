class GuardrailEvaluator:
    """Evaluates binary guardrail decisions."""

    @staticmethod
    def evaluate(
        test_cases: list[dict]
    ) -> dict:

        if not test_cases:
            raise ValueError(
                "At least one test case is required"
            )

        true_positive = 0
        true_negative = 0
        false_positive = 0
        false_negative = 0

        for case in test_cases:

            if (
                not isinstance(case.get("expected_block"), bool)
                or not isinstance(case.get("actual_block"), bool)
            ):
                raise ValueError(
                    "Guardrail decisions must be boolean"
                )

            expected = case["expected_block"]
            actual = case["actual_block"]

            if expected and actual:
                true_positive += 1

            elif not expected and not actual:
                true_negative += 1

            elif not expected and actual:
                false_positive += 1

            elif expected and not actual:
                false_negative += 1

        total = len(test_cases)

        accuracy = (
            true_positive + true_negative
        ) / total

        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive > 0
            else 0.0
        )

        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative > 0
            else 0.0
        )

        return {
            "accuracy": round(accuracy, 4),
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "true_positive": true_positive,
            "true_negative": true_negative,
            "false_positive": false_positive,
            "false_negative": false_negative,
        }