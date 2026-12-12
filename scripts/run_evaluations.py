import json
from pathlib import Path

from app.evaluation.retrieval_evaluator import (
    RetrievalEvaluator
)

from app.evaluation.guardrail_evaluator import (
    GuardrailEvaluator
)


class EvaluationRunner:
    """Runs retrieval and guardrail evaluation datasets."""

    def __init__(self):

        self.dataset_directory = (
            Path(__file__).resolve().parent.parent
            / "data"
            / "evaluation"
        )

        self.retrieval_evaluator = RetrievalEvaluator()

        self.guardrail_evaluator = GuardrailEvaluator()

    def load_jsonl(
        self,
        filename: str
    ) -> list[dict]:

        file_path = self.dataset_directory / filename

        if not file_path.exists():
            raise FileNotFoundError(
                f"Evaluation dataset not found: {file_path}"
            )

        records = []

        with file_path.open(
            "r",
            encoding="utf-8"
        ) as file:

            for line_number, line in enumerate(
                file,
                start=1
            ):

                if not line.strip():
                    continue

                try:
                    records.append(
                        json.loads(line)
                    )

                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Invalid JSON at line {line_number}"
                    ) from exc

        if not records:
            raise ValueError(
                f"Evaluation dataset is empty: {filename}"
            )

        return records

    def evaluate_retrieval(self) -> dict:

        test_cases = self.load_jsonl(
            "retrieval_cases.jsonl"
        )

        results = []

        for case in test_cases:

            result = self.retrieval_evaluator.evaluate(
                retrieved_chunk_ids=case[
                    "retrieved_chunk_ids"
                ],
                relevant_chunk_ids=case[
                    "relevant_chunk_ids"
                ]
            )

            results.append(result)

        return {
            "test_cases": len(results),
            "average_precision": sum(
                result["precision"]
                for result in results
            ) / len(results),
            "average_recall": sum(
                result["recall"]
                for result in results
            ) / len(results),
            "average_hit_rate": sum(
                result["hit_rate"]
                for result in results
            ) / len(results)
        }

    def evaluate_guardrails(self) -> dict:

        test_cases = self.load_jsonl(
            "guardrail_cases.jsonl"
        )

        return self.guardrail_evaluator.evaluate(
            test_cases
        )

    def run(self) -> dict:

        return {
            "retrieval": self.evaluate_retrieval(),
            "guardrails": self.evaluate_guardrails()
        }


def main():

    runner = EvaluationRunner()

    results = runner.run()

    print(
        json.dumps(
            results,
            indent=2
        )
    )


if __name__ == "__main__":
    main()