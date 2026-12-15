"""Evaluation runner.

    python scripts/run_evaluations.py                  # offline datasets in data/evaluation
    python scripts/run_evaluations.py --cases FILE     # live RAG evaluation
    python scripts/run_evaluations.py --cases - < FILE # same, cases on stdin

Live evaluation needs the app's settings and databases, so run it where the API
runs:

    docker exec -i secure-rag-chatbot-rag-api-1 \
        python scripts/run_evaluations.py --cases - < /path/outside/repo.jsonl

One JSON object per line:

    {"id": "emd", "question": "...", "reference_answer": "...",
     "evidence": ["exact text from the source PDF", ...]}

The chunks containing any evidence string are the relevant chunks. Use
"evidence": [] for a question the documents cannot answer. Keep case files out
of the repository: they quote confidential documents. Only case ids and numeric
scores are printed or sent to Langfuse.
"""

import argparse
import asyncio
import base64
import contextvars
import json
import os
import re
import sys
import time
import uuid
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

SCORE_NAMES = (
    "faithfulness",
    "answer_relevance",
    "answer_correctness",
    "retrieval_precision",
    "retrieval_recall",
    "hallucination",
)
# Ids are exported to Langfuse, so they may not carry free text.
CASE_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
# The gateway asks throttled callers to wait about a minute.
RATE_LIMIT_WAIT_SECONDS = 65
RATE_LIMIT_ATTEMPTS = 4


class RateLimited(RuntimeError):
    pass


class UnverifiedReference(ValueError):
    """A case's evidence does not occur in the indexed documents."""


def parse_cases(lines) -> list[dict]:
    """Validate live evaluation cases. Errors name the line, never its text."""

    cases, seen = [], set()

    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError:
            raise ValueError(f"Invalid JSON at line {number}") from None

        if not isinstance(case, dict):
            raise ValueError(f"Line {number} is not a JSON object")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not CASE_ID.fullmatch(case_id):
            raise ValueError(f"Line {number} needs an 'id' of A-Z, 0-9, _ . -")
        if case_id in seen:
            raise ValueError(f"Duplicate case id: {case_id}")
        for key in ("question", "reference_answer"):
            if not isinstance(case.get(key), str) or not case[key].strip():
                raise ValueError(f"Case {case_id} needs a non-empty '{key}'")
        evidence = case.get("evidence")
        if not isinstance(evidence, list) or not all(
            isinstance(item, str) and item.strip() for item in evidence
        ):
            raise ValueError(f"Case {case_id} needs an 'evidence' list")

        seen.add(case_id)
        cases.append(case)

    if not cases:
        raise ValueError("No evaluation cases")

    return cases


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()


def relevant_chunks(evidence: list[str], chunk_texts: dict) -> list[str]:
    """Chunk ids containing the evidence; every string must be found."""

    relevant = []
    for snippet in map(_normalize, evidence):
        found = [
            chunk_id for chunk_id, text in chunk_texts.items()
            if snippet in _normalize(text)
        ]
        if not found:
            raise UnverifiedReference(
                "Evidence not found in any authorized chunk; "
                "the reference is unverified"
            )
        relevant.extend(found)

    return list(dict.fromkeys(relevant))


def with_rate_limit_retry(call, sleep=time.sleep):
    for attempt in range(1, RATE_LIMIT_ATTEMPTS + 1):
        try:
            return call()
        except Exception as exc:
            limited = isinstance(exc, RateLimited) or (
                getattr(exc, "status_code", None) == 429
            )
            if not limited or attempt == RATE_LIMIT_ATTEMPTS:
                raise
            print("Rate limited; waiting...", file=sys.stderr)
            sleep(RATE_LIMIT_WAIT_SECONDS)


def score_answer(case: dict, outcome: dict, relevant_ids: list[str],
                 judges: dict, retry=with_rate_limit_retry) -> dict:
    """Score one pipeline outcome.

    A metric that cannot be computed is left out and listed in "errors"; it is
    never reported as zero.
    """

    scores, errors, reasons = {}, {}, {}

    if relevant_ids:
        retrieval = RetrievalEvaluator.evaluate(
            outcome["retrieved_ids"], relevant_ids
        )
        scores["retrieval_precision"] = retrieval["precision"]
        scores["retrieval_recall"] = retrieval["recall"]

    if outcome["status"] != "completed":
        return {"scores": scores, "errors": errors, "reasons": reasons}

    question, answer = case["question"], outcome["answer"]
    metrics = {
        "faithfulness": lambda: judges["faithfulness"].evaluate(
            question, answer, outcome["context"]
        ),
        "answer_relevance": lambda: judges["relevance"].evaluate(
            question, answer
        ),
        "answer_correctness": lambda: judges["correctness"].evaluate(
            question, answer, case["reference_answer"]
        ),
    }

    for name, call in metrics.items():
        try:
            result = retry(call)
        except Exception as exc:
            errors[name] = type(exc).__name__
            continue
        scores[name] = result["score"]
        reasons[name] = result["reason"]
        if name == "faithfulness":
            scores["hallucination"] = judges[
                "hallucination"
            ].from_faithfulness(result)["unsupported_risk"]

    return {"scores": scores, "errors": errors, "reasons": reasons}


class LangfuseScores:
    """Writes numeric scores through Langfuse's public API.

    Used instead of the SDK's queued create_score so that a rejected score
    is reported rather than silently dropped.
    """

    def __init__(self, host: str, public_key: str, secret_key: str,
                 transport=None):
        import httpx

        token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode()
        self.client = httpx.Client(
            base_url=host.rstrip("/"),
            headers={"Authorization": f"Basic {token}"},
            timeout=30.0,
            transport=transport,
        )

    def send(self, trace_id: str, scores: dict, metadata: dict) -> None:
        for name, value in scores.items():
            if name not in SCORE_NAMES:
                raise ValueError(f"Unknown score name: {name}")
            self.client.post("/api/public/scores", json={
                # Stable id: sending again updates instead of duplicating.
                "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{trace_id}/{name}")),
                "traceId": trace_id,
                "name": name,
                "value": float(value),
                "dataType": "NUMERIC",
                "metadata": metadata,
            }).raise_for_status()

    def fetch(self, trace_id: str) -> dict:
        response = self.client.get(
            "/api/public/v3/scores", params={"traceId": trace_id}
        )
        response.raise_for_status()
        return {item["name"]: item["value"] for item in response.json()["data"]}


class _UnsavedMemory:
    """A fresh conversation per question that is never written to PostgreSQL."""

    def get_or_create_conversation(self, user_id, conversation_id=None):
        from app.memory.conversation import Conversation

        return Conversation(user_id=user_id)

    def prepare_question(self, conversation, question, authorized_chunk_ids):
        return question

    def save_turn(self, *args):
        pass


class _Recorder:
    """Passes a pipeline component through and keeps what it returned."""

    def __init__(self, component, method: str):
        self.value = None

        def record(*args, **kwargs):
            self.value = getattr(component, method)(*args, **kwargs)
            return self.value

        setattr(self, method, record)


class LiveRAG:
    """The application's own secure pipeline, run as one authorized user."""

    def __init__(self, username: str):
        from sqlalchemy import text

        from app.config import settings
        from app.observability.otel_config import OpenTelemetryConfig

        settings.validate()
        OpenTelemetryConfig.configure()

        from app.metadata_db.postgres_connection import SessionLocal
        from app.services.authorization_service import AuthorizationService
        from app.services.service_container import (
            ServiceContainer,
            ServiceDependencies,
        )
        from app.services.user_resolver import UserResolver

        with SessionLocal() as db:
            self.user_id = db.execute(text(
                "SELECT user_id FROM custom_credentials "
                "WHERE username_normalized = :name"
            ), {"name": username.strip().casefold()}).scalar_one_or_none()
        if self.user_id is None:
            raise LookupError("Evaluation user not found")

        # NeMo's clients are bound to the loop they first run on, so every
        # question must use the same one.
        self.loop = asyncio.Runner()
        self.settings = settings
        self.session_factory = SessionLocal
        self.authorization = AuthorizationService(SessionLocal)
        self.container = ServiceContainer(ServiceDependencies(
            user_resolver=UserResolver(SessionLocal, uuid.UUID(int=0)),
            authorization_service=self.authorization,
        ))

    def chunk_texts(self) -> dict:
        """Current text of every chunk this user may read (read-only)."""
        from sqlalchemy import text

        allowed = {
            str(item) for item in
            self.authorization.get_authorized_chunk_ids(self.user_id)
        }
        with self.session_factory() as db:
            rows = db.execute(text(
                "SELECT chunk_id, payload->>'text' FROM chunks"
            )).all()
        return {
            str(chunk_id): body for chunk_id, body in rows
            if str(chunk_id) in allowed
        }

    def ask(self, question: str, top_k: int) -> dict:
        service, db = self.container.create_rag_service()
        try:
            retriever = _Recorder(service.retriever, "retrieve")
            context = _Recorder(service.context_builder, "build")
            service.retriever, service.context_builder = retriever, context
            service.memory_service = _UnsavedMemory()

            # The runner captured its context when created; pass the current
            # one so the pipeline's spans join this question's trace.
            response = self.loop.run(
                service.answer(self.user_id, question, top_k=top_k),
                context=contextvars.copy_context(),
            )
        finally:
            db.close()

        if "RATE_LIMITED" in str(response.get("reason")):
            raise RateLimited()

        return {
            "status": response["status"],
            "reason": response.get("reason"),
            "answer": response.get("answer") or "",
            "context": context.value or "",
            "retrieved_ids": [
                str(chunk["chunk_id"]) for chunk in retriever.value or []
            ],
        }


def summarize(results: list[dict]) -> dict:
    averages = {}
    for name in SCORE_NAMES:
        values = [r["scores"][name] for r in results if name in r["scores"]]
        if values:
            averages[name] = {
                "mean": round(sum(values) / len(values), 4),
                "cases": len(values),
            }
    return averages


def run_live(cases: list[dict], username: str, top_k: int,
             send: bool = True) -> dict:
    """Evaluate each case in its own Langfuse trace."""

    from opentelemetry import trace

    from app.evaluation.faithfulness_evaluator import FaithfulnessEvaluator
    from app.evaluation.hallucination_evaluator import HallucinationEvaluator
    from app.evaluation.relevance_evaluator import (
        CorrectnessEvaluator,
        RelevanceEvaluator,
    )

    rag = LiveRAG(username)
    llm = rag.container.llm_client
    faithfulness = FaithfulnessEvaluator(llm)
    judges = {
        "faithfulness": faithfulness,
        "hallucination": HallucinationEvaluator(faithfulness),
        "relevance": RelevanceEvaluator(llm),
        "correctness": CorrectnessEvaluator(llm),
    }

    langfuse = None
    if send:
        settings = rag.settings
        if not (settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY
                and settings.LANGFUSE_HOST):
            raise ValueError("Langfuse is not configured; use --no-langfuse")
        langfuse = LangfuseScores(
            settings.LANGFUSE_HOST,
            settings.LANGFUSE_PUBLIC_KEY,
            settings.LANGFUSE_SECRET_KEY,
        )

    run_id = uuid.uuid4().hex[:12]
    tracer = trace.get_tracer("secure_rag.evaluation")
    chunk_texts = rag.chunk_texts()
    results = []

    for case in cases:
        record = {"id": case["id"], "scores": {}, "errors": {}}
        results.append(record)

        def attempt():
            # A retried question gets a new trace, so only the attempt that
            # finished is scored.
            with tracer.start_as_current_span(
                "rag.evaluation",
                record_exception=False,
                set_status_on_exception=False,
            ) as span:
                span.set_attribute("rag.eval.case_id", case["id"])
                span.set_attribute("rag.eval.run_id", run_id)
                record["trace_id"] = format(
                    span.get_span_context().trace_id, "032x"
                )
                # Before any LLM call: an unverifiable case is not worth one.
                relevant = relevant_chunks(case["evidence"], chunk_texts)
                outcome = rag.ask(case["question"], top_k)
                record["status"] = outcome["status"]
                if outcome["status"] == "blocked":
                    record["blocked_reason"] = outcome["reason"]
                record.update(score_answer(case, outcome, relevant, judges))

        try:
            with_rate_limit_retry(attempt)
        except Exception as exc:
            record["errors"]["pipeline"] = type(exc).__name__

        print(f"evaluated {case['id']}", file=sys.stderr)

    trace.get_tracer_provider().force_flush()

    for record in results:
        if langfuse and record["scores"]:
            try:
                langfuse.send(record["trace_id"], record["scores"], {
                    "case_id": record["id"],
                    "run_id": run_id,
                    "top_k": top_k,
                    "judge_deployment": llm.deployment_name,
                })
                record["langfuse"] = "sent"
            except Exception as exc:
                record["errors"]["langfuse"] = type(exc).__name__

    return {
        "run_id": run_id,
        "top_k": top_k,
        "cases": results,
        "averages": summarize(results),
    }


def main():

    parser = argparse.ArgumentParser(description="Run RAG evaluations")
    parser.add_argument("--cases", help="JSONL file of live cases, or - for stdin")
    parser.add_argument("--username", help="default: INITIAL_ADMIN_USERNAME")
    parser.add_argument("--top-k", type=int, default=5, choices=range(1, 21),
                        metavar="1-20")
    parser.add_argument("--no-langfuse", action="store_true")
    parser.add_argument("--show-reasons", action="store_true",
                        help="print judge reasons; may quote documents")
    args = parser.parse_args()

    if args.cases:
        if args.cases == "-":
            cases = parse_cases(sys.stdin)
        else:
            with open(args.cases, encoding="utf-8") as file:
                cases = parse_cases(file)

        results = run_live(
            cases,
            args.username or os.getenv("INITIAL_ADMIN_USERNAME", ""),
            args.top_k,
            send=not args.no_langfuse,
        )
        if not args.show_reasons:
            for record in results["cases"]:
                record.pop("reasons", None)
    else:
        results = EvaluationRunner().run()

    print(
        json.dumps(
            results,
            indent=2
        )
    )

    # Non-zero when any metric or upload failed.
    if any(record["errors"] for record in results.get("cases", [])
           if isinstance(record, dict)):
        sys.exit(1)


if __name__ == "__main__":
    main()