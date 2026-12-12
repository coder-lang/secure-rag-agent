import json


class RelevanceEvaluator:
    """Evaluates answer relevance using an LLM judge."""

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

        system_prompt = """
You are an answer relevance evaluator.

Evaluate whether the answer directly addresses
the user's question.

Return only valid JSON:

{
    "score": 0.0,
    "reason": "Brief explanation"
}

Score must be between 0 and 1.

1 means highly relevant.
0 means completely irrelevant.
""".strip()

        user_prompt = f"""
QUESTION:
{question}

ANSWER:
{answer}
""".strip()

        response = self.judge_client.generate_answer(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.0,
            max_tokens=500
        )

        result = json.loads(response["answer"])

        score = float(result["score"])

        if not 0.0 <= score <= 1.0:
            raise ValueError(
                "Relevance score must be between 0 and 1"
            )

        return {
            "score": score,
            "reason": str(result["reason"]),
        }