"""RAG evaluation: judge parsing, metrics, failure handling, score export."""

import json

import httpx
import pytest

from app.evaluation.faithfulness_evaluator import (
    FaithfulnessEvaluator,
    JudgeResponseError,
)
from app.evaluation.hallucination_evaluator import HallucinationEvaluator
from app.evaluation.relevance_evaluator import (
    CorrectnessEvaluator,
    RelevanceEvaluator,
)
from app.evaluation.retrieval_evaluator import RetrievalEvaluator
from scripts.run_evaluations import (
    LangfuseScores,
    RateLimited,
    parse_cases,
    relevant_chunks,
    score_answer,
    summarize,
    with_rate_limit_retry,
)


class Judge:
    """Replays canned replies; an exception instance is raised instead."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def generate_answer(self, **kwargs):
        self.prompts.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return {"answer": reply}


def scored(score):
    return json.dumps({"score": score, "reason": "r"})


def claims(supported, total):
    items = [{"supported": i < supported} for i in range(total)]
    return json.dumps({"claims": items, "reason": "r"})


@pytest.mark.parametrize("reply", [
    None, "", "not json", "[1]", '{"score": 1}', '{"reason": "r"}',
    '{"score": "0.9", "reason": "r"}', '{"score": true, "reason": "r"}',
    '{"score": NaN, "reason": "r"}', '{"score": 1.5, "reason": "r"}',
    '{"score": -0.1, "reason": "r"}', '{"score": 1, "reason": null}',
])
def test_malformed_judge_reply_is_rejected_after_one_retry(reply):
    judge = Judge(reply, reply)
    with pytest.raises(JudgeResponseError):
        RelevanceEvaluator(judge).evaluate("q", "a")
    assert len(judge.prompts) == 2


def test_judge_recovers_on_retry_and_accepts_code_fences():
    judge = Judge("oops", f"```json\n{scored(0.5)}\n```")
    assert CorrectnessEvaluator(judge).evaluate("q", "a", "ref")["score"] == 0.5


def test_error_does_not_quote_the_judge_reply():
    with pytest.raises(JudgeResponseError) as error:
        RelevanceEvaluator(Judge("SECRET", "SECRET")).evaluate("q", "a")
    assert "SECRET" not in str(error.value)
    assert error.value.__cause__ is None


@pytest.mark.parametrize("supported,total,score", [
    (2, 2, 1.0), (1, 4, 0.25), (0, 3, 0.0), (0, 0, 1.0),
])
def test_faithfulness_and_hallucination_from_claims(supported, total, score):
    judge = Judge(claims(supported, total))
    result = HallucinationEvaluator(FaithfulnessEvaluator(judge)).evaluate(
        "q", "a", "context"
    )
    assert result["faithfulness_score"] == score
    assert result["unsupported_risk"] == round(1 - score, 4)


@pytest.mark.parametrize("value", [
    None, 3, ["x"], [{}], [{"supported": "true"}], [{"supported": 1}],
])
def test_malformed_claim_lists_are_rejected(value):
    reply = json.dumps({"claims": value, "reason": "r"})
    with pytest.raises(JudgeResponseError):
        FaithfulnessEvaluator(Judge(reply, reply)).evaluate("q", "a", "c")


def test_no_context_needs_no_judge():
    assert FaithfulnessEvaluator(Judge()).evaluate("q", "a", " ")["score"] == 0.0


def test_retrieval_precision_and_recall():
    result = RetrievalEvaluator.evaluate(["a", "b", "c", "d", "a"], ["a", "z"])
    assert (result["precision"], result["recall"]) == (0.25, 0.5)
    assert RetrievalEvaluator.evaluate([], ["a"])["recall"] == 0.0


def test_relevant_chunks_match_evidence_and_reject_unverified():
    texts = {"1": "EMD  INR 25\nlakh", "2": "other"}
    assert relevant_chunks(["emd inr 25 lakh"], texts) == ["1"]
    with pytest.raises(ValueError):
        relevant_chunks(["INR 99 lakh"], texts)


@pytest.mark.parametrize("line", [
    "{bad", "[]", '{"id": "has space"}',
    '{"id": "x", "question": "q", "reference_answer": "a"}',
    '{"id": "x", "question": "", "reference_answer": "a", "evidence": []}',
])
def test_invalid_cases_are_rejected(line):
    with pytest.raises(ValueError):
        parse_cases([line])


def judges(*replies):
    judge = Judge(*replies)
    faithfulness = FaithfulnessEvaluator(judge)
    return {
        "faithfulness": faithfulness,
        "hallucination": HallucinationEvaluator(faithfulness),
        "relevance": RelevanceEvaluator(judge),
        "correctness": CorrectnessEvaluator(judge),
    }


CASE = {"id": "x", "question": "q", "reference_answer": "ref"}
OUTCOME = {"status": "completed", "answer": "a", "context": "c",
           "retrieved_ids": ["1", "2"]}


def test_failed_metric_is_omitted_not_zeroed():
    result = score_answer(
        CASE, OUTCOME, ["1"],
        judges(TimeoutError(), "bad", "bad", scored(1)),
    )
    assert result["errors"] == {
        "faithfulness": "TimeoutError",
        "answer_relevance": "JudgeResponseError",
    }
    assert result["scores"] == {
        "retrieval_precision": 0.5, "retrieval_recall": 1.0,
        "answer_correctness": 1.0,
    }
    assert summarize([result])["answer_correctness"] == {"mean": 1.0, "cases": 1}
    assert "faithfulness" not in summarize([result])


def test_blocked_answer_is_not_judged():
    result = score_answer(CASE, {**OUTCOME, "status": "blocked"}, [], judges())
    assert result["scores"] == {}


def test_rate_limit_is_retried_then_raised():
    waits, calls = [], []

    def call():
        calls.append(1)
        raise RateLimited()

    with pytest.raises(RateLimited):
        with_rate_limit_retry(call, sleep=waits.append)
    assert (len(calls), len(waits)) == (4, 3)


def langfuse(handler):
    return LangfuseScores(
        "https://lf.test", "pk", "sk", transport=httpx.MockTransport(handler)
    )


def test_scores_are_sent_without_text_and_with_stable_ids():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={})

    client = langfuse(handler)
    for _ in range(2):
        client.send("t1", {"faithfulness": 1}, {"case_id": "x"})
    assert set(bodies[0]) == {
        "id", "traceId", "name", "value", "dataType", "metadata"
    }
    assert bodies[0]["id"] == bodies[1]["id"]


def test_rejected_score_raises():
    client = langfuse(lambda request: httpx.Response(401))
    with pytest.raises(httpx.HTTPStatusError):
        client.send("t1", {"faithfulness": 1}, {})
    with pytest.raises(ValueError):
        client.send("t1", {"answer_text": 1}, {})
