from app.evaluation.faithfulness_evaluator import ask_judge, parse_score


def _parse_scored(result: dict) -> dict:
    return {"score": parse_score(result), "reason": result["reason"]}


class RelevanceEvaluator:
    """Evaluates answer relevance using an LLM judge."""

    INSTRUCTIONS = """
You are an answer relevance evaluator.

Judge only whether the answer addresses what the question asks. Do not judge
whether it is true.

1.0: directly answers every part of the question.
0.5: answers only part of it, or buries the answer in unrelated material.
0.0: off topic, or says the information is unavailable without answering.

JSON format:
{"score": 0.0, "reason": "Brief explanation"}
"""

    def __init__(self, judge_client):
        self.judge_client = judge_client

    def evaluate(
        self,
        question: str,
        answer: str
    ) -> dict:

        if not question.strip():
            raise ValueError("Question cannot be empty")

        if not answer.strip():
            return {
                "score": 0.0,
                "reason": "Empty answer",
            }

        return ask_judge(
            self.judge_client,
            self.INSTRUCTIONS,
            {"question": question, "answer": answer},
            _parse_scored,
        )


class CorrectnessEvaluator:
    """Compares an answer with a human-verified reference answer."""

    INSTRUCTIONS = """
You are an answer correctness evaluator.

Compare the answer with the reference answer, which has been verified and is
the only standard of truth.

1.0: states the same facts; wording and extra consistent detail are fine.
0.5: partly correct, or omits a material part of the reference.
0.0: contradicts the reference, gives a different value, or says the
     information is unavailable although the reference provides it.

If the reference says the information is not available, an answer that also
says so is 1.0 and an answer that asserts a value is 0.0.

JSON format:
{"score": 0.0, "reason": "Brief explanation"}
"""

    def __init__(self, judge_client):
        self.judge_client = judge_client

    def evaluate(
        self,
        question: str,
        answer: str,
        reference_answer: str
    ) -> dict:

        if not question.strip():
            raise ValueError("Question cannot be empty")

        if not reference_answer.strip():
            raise ValueError("Reference answer cannot be empty")

        if not answer.strip():
            return {
                "score": 0.0,
                "reason": "Empty answer",
            }

        return ask_judge(
            self.judge_client,
            self.INSTRUCTIONS,
            {
                "question": question,
                "reference_answer": reference_answer,
                "answer": answer,
            },
            _parse_scored,
        )
