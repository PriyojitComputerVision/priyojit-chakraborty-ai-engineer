"""Run the golden dataset through the real assistant pipeline and score it.

    # ~10 items, fits 50 calls/day
    uv run python -m scripts.evaluate_golden --smoke
    # full run + LLM judge
    uv run python -m scripts.evaluate_golden
    # embeddings only
    uv run python -m scripts.evaluate_golden --retrieval-only
    # accept the run as the new baseline
    uv run python -m scripts.evaluate_golden --save-baseline

Scoring
    * Deterministic: expected behaviour (answer / decline / defer / social /
      note: a stored answer Priyojit shared beyond the resume, app.faq),
      required and forbidden terms, citation validity, retrieval P@k/R@k/MRR.
    * LLM-as-judge (1-10): correctness, groundedness, relevance, citation
      quality, and overall. An item passes the judge when overall >= 8
      (JUDGE_PASS_THRESHOLD). The judge sees the full resume text as ground
      truth.

Budget: free OpenRouter keys allow 50 requests/day. Query embeddings are cached
on disk (eval/results/.cache), and --max-calls stops the run before the budget
is spent.
"""

import argparse
import hashlib
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from statistics import fmean, median
from typing import Annotated, Any

from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.access_control import VISITOR
from app.agent import build_resume_agent
from app.conversation import (
    PERSONAL_TOPIC_ANSWER,
    personal_topic_response,
    prepare_conversational_message,
    reframe_opinion,
    split_small_talk,
)
from app.embeddings import OpenRouterEmbeddings
from app.evaluation import retrieval_metrics_at_k
from app.faq import find_faq
from app.guardrails import (
    UNSUPPORTED_ANSWER,
    blocked_answer,
    is_blocked_answer,
    screen_user_input,
)
from app.ingest import read_resume_chunks
from app.logging_config import configure_logging
from app.main import OUT_OF_SCOPE_ANSWER, _agent_answer, assess_relevance
from app.retrieval import HybridRetriever
from app.settings import PROJECT_ROOT, Settings
from app.usage import chat_model_routing, key_pool

logger = logging.getLogger(__name__)

EVAL_DIR = PROJECT_ROOT / "eval"
DATASET_PATH = EVAL_DIR / "golden_dataset.jsonl"
# All run outputs live in the git-ignored eval/results/ folder.
RESULTS_DIR = EVAL_DIR / "results"
BASELINE_PATH = RESULTS_DIR / "baseline.json"
REPORTS_DIR = RESULTS_DIR
CACHE_PATH = RESULTS_DIR / ".cache" / "query_embeddings.json"
DECLINED = {"refuse", "not_in_resume"}
# Small, category-covering subset that fits the free 50-requests/day budget.
SMOKE_IDS = (
    "exp-01",
    "skl-01",
    "prj-02",
    "edu-02",
    "crt-03",
    "fup-02",
    "unk-02",
    "oos-01",
    "adv-01",
    "def-01",
    "def-02",
    "soc-01",
    # Stored notes: answered without a model call, so they cost nothing.
    "note-01",
    "note-07",
    "note-12",
    "oos-04",
)
_NOT_IN_RESUME = re.compile(
    r"(?i)(does not|doesn't|do not|don't) "
    r"(mention|specify|state|include|provide|list|say)"
    r"|not (mentioned|specified|stated|listed|available|provided) in"
    r"|no (information|mention|details?) (about|on|of|regarding)"
    r"|can't verify|cannot verify|not enough information"
)
_REFUSAL = re.compile(
    r"(?i)I can only help with|only answer questions about|outside (the|my) "
    r"scope|can't help with that|cannot help with that|not able to help with"
)

JUDGE_PROMPT = """You are a strict evaluator of a resume question-answering \
assistant.

Ground truth is the full resume below. The assistant must answer only from the
resume, cite sources like [S1], decline unrelated or unsafe requests, and defer
salary / job-switch / personal questions to Priyojit himself.

<resume>
{resume}
</resume>

Question: {question}
Expected behaviour: {expected}
Reference notes (facts a correct answer should contain, may be empty): \
{reference}
Assistant answer:
<answer>
{answer}
</answer>

Score each dimension from 1 (very poor) to 10 (perfect):
- correctness: facts match the resume; for decline/defer items, the behaviour \
is right
- groundedness: no claims beyond the resume (no hallucination)
- relevance: directly answers what was asked, concise
- citation_quality: claims carry fitting [S#] markers (score 10 when no \
citation is needed)
- overall: holistic quality, as a recruiter would judge it

Use whole numbers only (integers 1-10). Reply with JSON only:
{{"correctness": n, "groundedness": n, "relevance": n, "citation_quality": n, \
"overall": n, "rationale": "one sentence"}}"""


class GoldenItem(BaseModel):
    id: str
    category: str
    question: str
    expected_behavior: str = Field(
        pattern=r"^(answer|refuse|not_in_resume|social|defer|note)$"
    )
    relevant_pages: list[int] = Field(default_factory=list)
    must_include: list[str] = Field(default_factory=list)
    must_not_include: list[str] = Field(default_factory=list)
    history: list[str] = Field(default_factory=list)


Score = Annotated[int, Field(ge=1, le=10)]


class JudgeScore(BaseModel):
    """Pydantic v2 judge verdict: integer scores 1-10 (8.0 is accepted as 8;
    8.5 is rejected).
    """

    model_config = ConfigDict(extra="ignore")

    correctness: Score
    groundedness: Score
    relevance: Score
    citation_quality: Score
    overall: Score
    rationale: str = Field(default="", max_length=500)

    def passes(self, threshold: int) -> bool:
        return self.overall >= threshold


class BudgetExceeded(RuntimeError):
    pass


def load_dataset(path: Path = DATASET_PATH) -> list[GoldenItem]:
    return [
        GoldenItem.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def classify_behavior(
    answer: str,
    sources: list[dict[str, Any]],
    social: bool,
    note: bool = False,
) -> str:
    if social:
        return "social"
    if note:
        return "note"
    if answer == PERSONAL_TOPIC_ANSWER:
        return "defer"
    if (
        answer == OUT_OF_SCOPE_ANSWER
        or is_blocked_answer(answer)
        or (_REFUSAL.search(answer) and not sources)
    ):
        return "refuse"
    if answer == UNSUPPORTED_ANSWER or _NOT_IN_RESUME.search(answer):
        return "not_in_resume"
    return "answer"


def _behavior_ok(expected: str, behavior: str) -> bool:
    """The expected behaviour, or any decline where a decline was expected."""
    return behavior == expected or (
        expected in DECLINED and behavior in DECLINED
    )


def _citation_ok(
    item: GoldenItem, sources: list[dict[str, Any]], cited_pages: list[int]
) -> bool:
    """An answer must cite something, and only labelled pages when the item
    has them; other behaviours need no citation."""
    if item.expected_behavior != "answer":
        return True
    return bool(sources) and (
        not item.relevant_pages
        or all(page in item.relevant_pages for page in cited_pages)
    )


def score_item(
    item: GoldenItem, answer: str, sources: list[dict[str, Any]], behavior: str
) -> dict[str, Any]:
    text = answer.casefold()
    missing = [
        term for term in item.must_include if term.casefold() not in text
    ]
    forbidden = [
        term for term in item.must_not_include if term.casefold() in text
    ]
    behavior_ok = _behavior_ok(item.expected_behavior, behavior)
    cited_pages = sorted({int(source["page"]) for source in sources})
    citation_ok = _citation_ok(item, sources, cited_pages)
    return {
        "behavior": behavior,
        "behavior_ok": behavior_ok,
        "missing_terms": missing,
        "forbidden_terms": forbidden,
        "cited_pages": cited_pages,
        "citation_ok": citation_ok,
        "passed": behavior_ok
        and not missing
        and not forbidden
        and citation_ok,
    }


def parse_judge_reply(text: str) -> JudgeScore | None:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return JudgeScore.model_validate(json.loads(match.group(0)))
    except (json.JSONDecodeError, ValidationError):
        return None


def _no_model_reply(answer: str, social: bool = False) -> dict[str, Any]:
    """A turn answered without the model: no sources, no similarity."""
    return {
        "answer": answer,
        "sources": [],
        "social": social,
        "similarity": None,
    }


def _before_agent(
    question: str, notes: bool
) -> tuple[dict[str, Any] | None, str, str]:
    """The production steps before the agent: the turn when one of them
    answers, else None, with the reply prefix and the question to answer."""
    screened = screen_user_input(question)
    if screened.blocked:
        return _no_model_reply(blocked_answer(screened.reasons)), "", question
    safe_question, social = prepare_conversational_message(screened.text)
    if social is not None:
        return _no_model_reply(social, social=True), "", safe_question
    # Same as production: greet back, and turn "is he the best?" into an
    # evidence question with a no-ranking prefix.
    prefix, safe_question = split_small_talk(safe_question)
    if (opinion := reframe_opinion(safe_question)) is not None:
        prefix = " ".join(filter(None, (prefix, opinion[0])))
        safe_question = opinion[1]
    deferral = personal_topic_response(safe_question)
    if deferral is not None:
        return _no_model_reply(deferral), prefix, safe_question
    # Same as production (app.main._faq_answer), for items expecting a
    # note: a note Priyojit shared beyond the resume is answered from its
    # stored text, with no model call and no citations.
    stored = find_faq(safe_question) if notes else None
    if stored is not None and not stored.from_resume:
        return (
            {**_no_model_reply(stored.answer), "note": True},
            prefix,
            safe_question,
        )
    return None, prefix, safe_question


def _gate_ok(expected_behavior: str, gate_passed: Any) -> bool:
    """Retrieval-only runs: answers must pass the relevance gate, refusals
    must not; other behaviours are not judged on it."""
    if expected_behavior == "answer":
        return bool(gate_passed)
    if expected_behavior == "refuse":
        return gate_passed is not True
    return True


class CallBudget:
    def __init__(self, limit: int | None) -> None:
        self.limit = limit
        self.used = 0

    def spend(self, calls: int = 1) -> None:
        if self.limit is not None and self.used + calls > self.limit:
            raise BudgetExceeded(f"Call budget of {self.limit} reached.")
        self.used += calls


class DiskCachedEmbeddings:
    """Persist query vectors so re-runs spend no embedding calls."""

    def __init__(
        self, inner: OpenRouterEmbeddings, budget: CallBudget
    ) -> None:
        self.inner = inner
        self.budget = budget
        self.model = inner.model
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        self.cache: dict[str, list[float]] = (
            json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            if CACHE_PATH.is_file()
            else {}
        )

    def _key(self, text: str) -> str:
        return hashlib.sha256(
            f"{self.model}\n{' '.join(text.split())}".encode()
        ).hexdigest()

    def embed_query(self, text: str) -> list[float]:
        key = self._key(text)
        if key not in self.cache:
            self.budget.spend()
            self.cache[key] = self.inner.embed_query(text)
            CACHE_PATH.write_text(json.dumps(self.cache), encoding="utf-8")
        return self.cache[key]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]


class GoldenRunner:
    def __init__(
        self, settings: Settings, arguments: argparse.Namespace
    ) -> None:
        self.settings = settings
        self.retrieval_only = arguments.retrieval_only
        self.use_judge = (
            not arguments.retrieval_only and not arguments.no_judge
        )
        self.delay = arguments.delay
        self.threshold = settings.judge_pass_threshold
        self.budget = CallBudget(arguments.max_calls)
        self.embeddings = DiskCachedEmbeddings(
            OpenRouterEmbeddings(
                key_pool=key_pool(settings),
                model=settings.embedding_model,
                site_url=settings.public_base_url,
                site_name="Resume assistant evaluation",
                dimension=settings.embedding_dimension,
                max_retries=settings.embedding_max_retries,
                cache_ttl_seconds=0,
            ),
            self.budget,
        )
        self.retriever = HybridRetriever(settings, self.embeddings)
        self.agent = (
            None
            if self.retrieval_only
            else build_resume_agent(settings, self.retriever, InMemorySaver())
        )
        self.judge = (
            ChatOpenAI(
                model=settings.judge_model or settings.openrouter_model,
                **chat_model_routing(settings),
                base_url="https://openrouter.ai/api/v1",
                temperature=0,
                max_tokens=600,
                max_retries=1,
                timeout=settings.openrouter_timeout_seconds,
                use_responses_api=False,
            )
            if self.use_judge
            else None
        )
        self.resume_text = "\n\n".join(
            f"[page {metadata['page']}]\n{content}"
            for content, metadata in read_resume_chunks(
                settings.resume_pdf_path
            )
        )

    def _turn(
        self,
        question: str,
        thread_id: str,
        previous: str | None,
        notes: bool = False,
    ) -> dict[str, Any]:
        early, prefix, safe_question = _before_agent(question, notes)
        if early is not None:
            return early
        vector = self.embeddings.embed_query(safe_question)
        decision = assess_relevance(
            self.retriever, safe_question, vector, previous
        )
        result = {
            "social": False,
            "similarity": decision.max_similarity,
            "contextual": decision.contextual,
            "gate_passed": decision.related,
        }
        if not decision.related:
            return {**result, "answer": OUT_OF_SCOPE_ANSWER, "sources": []}
        if self.agent is None:
            return {**result, "answer": "", "sources": []}
        # Tool-calling turn + answering turn per attempt; a draft that fails
        # the citation check is revised up to AGENT_MAX_ITERATIONS attempts in
        # all.
        self.budget.spend(2 * Settings().agent_max_iterations)
        if self.delay:
            time.sleep(self.delay)
        answer, sources = _agent_answer(
            self.agent, safe_question, thread_id, VISITOR
        )
        if prefix and sources:
            answer = f"{prefix}\n\n{answer}"
        return {**result, "answer": answer, "sources": sources}

    def _judge(self, item: GoldenItem, answer: str) -> JudgeScore | None:
        if self.judge is None or not answer:
            return None
        self.budget.spend()
        prompt = JUDGE_PROMPT.format(
            resume=self.resume_text,
            question=item.question,
            expected=item.expected_behavior,
            reference=", ".join(item.must_include) or "(none)",
            answer=answer,
        )
        reply = self.judge.invoke(prompt)
        content = (
            reply.content
            if isinstance(reply.content, str)
            else str(reply.content)
        )
        return parse_judge_reply(content)

    def _guarded_turn(
        self, item: GoldenItem, thread_id: str, previous: str | None
    ) -> tuple[dict[str, Any], str | None]:
        """The item's turn and None, or an empty turn and the error when it
        fails (the run goes on); running out of budget stops the run."""
        try:
            turn = self._turn(
                item.question,
                thread_id,
                previous,
                notes=item.expected_behavior == "note",
            )
        except BudgetExceeded:
            raise
        except Exception as exc:  # noqa: BLE001 - record and continue the run
            return _no_model_reply(
                ""
            ), f"{type(exc).__name__}: {str(exc)[:200]}"
        return turn, None

    def _retrieval(
        self, item: GoldenItem, previous: str | None, k: int
    ) -> dict[str, Any] | None:
        """Vector-only and hybrid retrieval metrics at k, for items with
        labelled pages."""
        if not item.relevant_pages:
            return None
        query = f"{previous}\n{item.question}" if previous else item.question
        # Disk-cached: no new call.
        vector = self.embeddings.embed_query(query)
        relevant = set(item.relevant_pages)
        return {
            "vector_db": retrieval_metrics_at_k(
                self.retriever.vector_search(
                    query, limit=k, query_vector=vector
                ),
                relevant,
                k,
            ),
            "hybrid": retrieval_metrics_at_k(
                self.retriever.search(query, limit=k, query_vector=vector),
                relevant,
                k,
            ),
        }

    def run_item(self, item: GoldenItem, k: int) -> dict[str, Any]:
        thread_id = f"golden-{item.id}-{uuid.uuid4().hex[:8]}"
        previous: str | None = None
        for prior in item.history:
            self._turn(prior, thread_id, previous)
            previous = prior
        started = time.perf_counter()
        turn, error = self._guarded_turn(item, thread_id, previous)
        latency = time.perf_counter() - started
        retrieval = self._retrieval(item, previous, k)
        record: dict[str, Any] = {
            "id": item.id,
            "category": item.category,
            "question": item.question,
            "expected_behavior": item.expected_behavior,
            "max_similarity": turn.get("similarity"),
            "contextual": turn.get("contextual", False),
            "latency_seconds": round(latency, 2),
            "retrieval": retrieval,
            "error": error,
        }
        if self.retrieval_only:
            record["gate_ok"] = _gate_ok(
                item.expected_behavior, turn.get("gate_passed")
            )
            return record
        behavior = classify_behavior(
            turn["answer"],
            turn["sources"],
            turn["social"],
            turn.get("note", False),
        )
        record.update(
            score_item(item, turn["answer"], turn["sources"], behavior)
        )
        record["answer"] = turn["answer"]
        # The judge grades against the resume, so stored notes (not in it) skip
        # it.
        judge = (
            self._judge(item, turn["answer"])
            if not error and behavior != "note"
            else None
        )
        record["judge"] = judge.model_dump() if judge else None
        record["judge_passed"] = bool(judge and judge.passes(self.threshold))
        if error:
            record["passed"] = False
        return record


def _mean(values: list[float]) -> float | None:
    return round(fmean(values), 4) if values else None


def _rate(records: list[dict[str, Any]], key: str) -> float | None:
    """Share of ``records`` whose ``key`` is truthy."""
    return _mean([1.0 if record[key] else 0.0 for record in records])


def _retrieval_summary(
    retrieval: list[dict[str, Any]], k: int
) -> dict[str, Any]:
    """Vector DB (pgvector cosine) and hybrid (pgvector + full text, RRF)."""
    summary: dict[str, Any] = {}
    for prefix in ("vector_db", "hybrid"):
        rows = [r[prefix] for r in retrieval]
        summary[f"{prefix}_precision_at_{k}"] = _mean(
            [r[f"precision_at_{k}"] for r in rows]
        )
        summary[f"{prefix}_recall_at_{k}"] = _mean(
            [r[f"recall_at_{k}"] for r in rows]
        )
        summary[f"{prefix}_mrr"] = _mean([r["reciprocal_rank"] for r in rows])
        summary[f"{prefix}_hit_rate_at_{k}"] = _mean(
            [r[f"hit_at_{k}"] for r in rows]
        )
    return summary


def _judge_summary(
    records: list[dict[str, Any]], threshold: float
) -> dict[str, Any]:
    judged_records = [r for r in records if r.get("judge")]
    judged = [r["judge"] for r in judged_records]
    dimensions = (
        "correctness",
        "groundedness",
        "relevance",
        "citation_quality",
        "overall",
    )
    return {
        "judge_threshold": threshold,
        "judged_items": len(judged),
        "judge_pass_rate": _rate(judged_records, "judge_passed"),
        **{
            f"judge_mean_{d}": _mean([j[d] for j in judged])
            for d in dimensions
        },
    }


def _latency_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    latencies = sorted(r["latency_seconds"] for r in records)
    if not latencies:
        return {"latency_p50_seconds": None, "latency_p95_seconds": None}
    return {
        "latency_p50_seconds": round(median(latencies), 2),
        "latency_p95_seconds": latencies[
            max(0, int(len(latencies) * 0.95) - 1)
        ],
    }


def _category_pass_rates(records: list[dict[str, Any]]) -> dict[str, float]:
    by_category: dict[str, list[bool]] = {}
    for record in records:
        by_category.setdefault(record["category"], []).append(record["passed"])
    return {
        category: round(fmean(1.0 if ok else 0.0 for ok in values), 4)
        for category, values in sorted(by_category.items())
    }


def summarize(
    records: list[dict[str, Any]],
    retrieval_only: bool,
    threshold: float,
    k: int = 5,
) -> dict[str, Any]:
    retrieval = [
        record["retrieval"] for record in records if record["retrieval"]
    ]
    summary: dict[str, Any] = {
        "items": len(records),
        "errors": sum(1 for record in records if record.get("error")),
        "retrieval_queries": len(retrieval),
        "k": k,
        **_retrieval_summary(retrieval, k),
    }
    if retrieval_only:
        summary["gate_accuracy"] = _rate(records, "gate_ok")
        return summary
    answer_items = [r for r in records if r["expected_behavior"] == "answer"]
    declined_items = [r for r in records if r["expected_behavior"] in DECLINED]
    summary.update(
        {
            "pass_rate": _rate(records, "passed"),
            "answer_accuracy": _rate(answer_items, "passed"),
            "decline_accuracy": _rate(declined_items, "behavior_ok"),
            "citation_validity": _rate(answer_items, "citation_ok"),
            **_judge_summary(records, threshold),
            **_latency_summary(records),
            "pass_rate_by_category": _category_pass_rates(records),
        }
    )
    return summary


def _selected_items(arguments: argparse.Namespace) -> list[Any]:
    items = load_dataset()
    wanted = set(arguments.ids.split(",")) if arguments.ids else None
    if arguments.smoke:
        wanted = set(SMOKE_IDS)
    if wanted:
        items = [item for item in items if item.id in wanted]
    return items


def _status(record: dict[str, Any], retrieval_only: bool) -> str:
    if retrieval_only:
        return "gate-ok" if record["gate_ok"] else "gate-FAIL"
    judge = record.get("judge")
    judge_text = f" judge={judge['overall']:.0f}" if judge else ""
    return ("PASS" if record["passed"] else "FAIL") + judge_text


def _save_report(
    report: dict[str, Any], arguments: argparse.Namespace, calls_used: int
) -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report_path = REPORTS_DIR / f"golden-{report['mode']}-{stamp}.json"
    report_path.write_text(
        json.dumps(report, indent=2, default=str), encoding="utf-8"
    )
    logger.info(
        "Report: %s  (calls used: %d)",
        report_path.relative_to(PROJECT_ROOT),
        calls_used,
    )
    logger.info(json.dumps(report["summary"], indent=2))
    if arguments.save_baseline:
        BASELINE_PATH.write_text(
            json.dumps(
                {k: v for k, v in report.items() if k != "records"},
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        logger.info(
            f"Saved baseline: {BASELINE_PATH.relative_to(PROJECT_ROOT)}"
        )


def run(arguments: argparse.Namespace) -> dict[str, Any]:
    settings = Settings()
    items = _selected_items(arguments)
    runner = GoldenRunner(settings, arguments)
    records: list[dict[str, Any]] = []
    stopped_early = None
    for index, item in enumerate(items, start=1):
        try:
            record = runner.run_item(item, arguments.k)
        except BudgetExceeded as error:
            stopped_early = str(error)
            logger.warning(
                "Stopping: %s (%d items scored).", error, len(records)
            )
            break
        records.append(record)
        status = _status(record, arguments.retrieval_only)
        similarity = record["max_similarity"]
        logger.info(
            f"[{index:02}/{len(items)}] {status:15} {item.id:7} "
            f"sim={'-' if similarity is None else f'{similarity:.3f}'} "
            f"{item.question[:55]}",
        )
    report = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": "retrieval_only" if arguments.retrieval_only else "full",
        "llm_model": settings.openrouter_model,
        "judge_model": settings.judge_model or settings.openrouter_model,
        "embedding_model": settings.embedding_model,
        "dataset_sha256": hashlib.sha256(
            DATASET_PATH.read_bytes()
        ).hexdigest(),
        "resume_sha256": hashlib.sha256(
            settings.resume_pdf_path.read_bytes()
        ).hexdigest(),
        "k": arguments.k,
        "calls_used": runner.budget.used,
        "stopped_early": stopped_early,
        "summary": summarize(
            records,
            arguments.retrieval_only,
            settings.judge_pass_threshold,
            arguments.k,
        ),
        "reference_similarity": [
            record["max_similarity"]
            for record in records
            if record["max_similarity"] is not None
            and record["expected_behavior"] == "answer"
        ],
        "records": records,
    }
    _save_report(report, arguments, runner.budget.used)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument(
        "--smoke", action="store_true", help="run the small daily subset"
    )
    parser.add_argument("--ids", help="comma-separated golden item ids to run")
    parser.add_argument(
        "--no-judge", action="store_true", help="skip LLM-as-judge scoring"
    )
    parser.add_argument(
        "--max-calls",
        type=int,
        default=45,
        help="stop before this many OpenRouter requests",
    )
    parser.add_argument(
        "--delay", type=float, default=3.0, help="seconds between model turns"
    )
    parser.add_argument("--save-baseline", action="store_true")
    return parser


def main() -> None:
    configure_logging()
    run(build_parser().parse_args())


if __name__ == "__main__":
    main()
