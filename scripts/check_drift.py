"""Check for drift and print one verdict: embedding drift, data drift, model
drift or no drift.

    # embedding + data drift (cheap)
    uv run python -m scripts.check_drift
    # + golden eval vs baseline (uses the LLM)
    uv run python -m scripts.check_drift --model
    uv run python -m scripts.check_drift \\
        --report eval/results/golden-full-....json

Evidence per drift type
    embedding drift  re-embedded chunks no longer match stored vectors, the
                     embedding model name changed, or vector-DB Precision@5 /
                     Recall@5 / MRR fell below the baseline.
    data drift       the index is stale or empty, production query
                     similarity shifted (PSI / KS), or production outcome
                     rates moved.
    model drift      LLM answer quality on the golden set (pass rate, judge
                     scores, citations) fell below the baseline, or the LLM
                     changed.

Output
    Human mode logs every check and ends with "DRIFT VERDICT: ...".
    --json writes a single JSON object to stdout (logs stay on stderr), e.g.
    {"verdict": ["embedding_drift"], "label": "EMBEDDING DRIFT",
     "exit_code": 4, ...}

Exit code (bit flags, so CI can tell which drift happened)
    0  no drift
    4  embedding drift      8  data drift      16  model drift
    combinations add up: 20 = embedding + model drift, 28 = all three.
    1 and 2 keep their usual meaning (crash / bad command-line arguments).
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from app.drift import (
    MODEL_METRIC_TOLERANCES,
    RETRIEVAL_METRIC_TOLERANCES,
    DriftCheck,
    check_embedding_drift,
    check_index_freshness,
    classify_distribution_shift,
    compare_to_baseline,
    diagnose_drift,
    production_outcome_rates,
    production_similarity_scores,
)
from app.embeddings import OpenRouterEmbeddings
from app.logging_config import configure_logging
from app.settings import PROJECT_ROOT, Settings
from app.usage import key_pool

logger = logging.getLogger(__name__)

BASELINE_PATH = PROJECT_ROOT / "eval" / "results" / "baseline.json"
ICONS = {"ok": "OK   ", "warn": "WARN ", "alert": "ALERT", "skipped": "SKIP "}
LOG_LEVELS = {
    "ok": logging.INFO,
    "warn": logging.WARNING,
    "alert": logging.ERROR,
    "skipped": logging.INFO,
}


def _load_baseline() -> dict | None:
    if not BASELINE_PATH.is_file():
        return None
    return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))


def data_drift_checks(settings: Settings, days: int) -> list[DriftCheck]:
    checks = [check_index_freshness(settings)]
    embeddings = OpenRouterEmbeddings(
        key_pool=key_pool(settings),
        model=settings.embedding_model,
        site_url=settings.public_base_url,
        site_name="Resume assistant drift check",
        dimension=settings.embedding_dimension,
        max_retries=settings.embedding_max_retries,
    )
    checks.append(check_embedding_drift(settings, embeddings))

    baseline = _load_baseline()
    reference = (baseline or {}).get("reference_similarity") or []
    current = production_similarity_scores(settings, days)
    if reference:
        checks.append(
            classify_distribution_shift(reference, current, "query_similarity")
        )
    else:
        checks.append(
            DriftCheck(
                name="query_similarity",
                status="skipped",
                detail="No baseline; run scripts.evaluate_golden "
                "--save-baseline.",
            )
        )

    rates = production_outcome_rates(settings, days)
    status = "ok"
    if rates.get("turns", 0) >= 20 and (
        rates.get("out_of_scope_rate", 0) > 0.5
        or rates.get("unsupported_answer_rate", 0) > 0.3
        or rates.get("service_error_rate", 0) > 0.1
    ):
        status = "warn"
    checks.append(
        DriftCheck(
            name="production_outcomes",
            status=status if rates.get("turns") else "skipped",
            detail=f"Last {days} days of chat outcomes.",
            metrics=rates,
        )
    )
    return checks


def golden_drift_checks(report_path: Path | None) -> list[DriftCheck]:
    """Compare a golden report with the baseline: vector-DB ranking metrics
    feed embedding drift, LLM answer metrics feed model drift."""
    baseline = _load_baseline()
    if baseline is None:
        detail = "No baseline; run scripts.evaluate_golden --save-baseline."
        return [
            DriftCheck(
                name="retrieval_quality", status="skipped", detail=detail
            ),
            DriftCheck(name="model_quality", status="skipped", detail=detail),
        ]
    if report_path is None:
        from scripts.evaluate_golden import build_parser, run

        report = run(build_parser().parse_args(["--smoke", "--delay", "3"]))
    else:
        report = json.loads(report_path.read_text(encoding="utf-8"))

    retrieval = compare_to_baseline(
        report["summary"],
        baseline["summary"],
        RETRIEVAL_METRIC_TOLERANCES,
        "retrieval_quality",
    )
    if report.get("embedding_model") != baseline.get("embedding_model"):
        retrieval.status = "alert"
        retrieval.detail += (
            f" Embedding model changed: {baseline.get('embedding_model')} -> "
            f"{report.get('embedding_model')}; re-ingest the index."
        )
    model = compare_to_baseline(
        report["summary"],
        baseline["summary"],
        MODEL_METRIC_TOLERANCES,
        "model_quality",
    )
    if report.get("llm_model") != baseline.get("llm_model"):
        model.status = "alert" if model.status == "alert" else "warn"
        model.detail += (
            f" LLM changed: {baseline.get('llm_model')} -> "
            f"{report.get('llm_model')}."
        )
    return [retrieval, model]


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(
        description="Resume assistant drift checks."
    )
    parser.add_argument(
        "--days", type=int, default=7, help="production window"
    )
    parser.add_argument(
        "--model", action="store_true", help="run golden eval vs baseline"
    )
    parser.add_argument(
        "--report", type=Path, help="compare an existing golden report"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="write the verdict as JSON to stdout",
    )
    arguments = parser.parse_args()

    settings = Settings()
    checks = data_drift_checks(settings, arguments.days)
    if arguments.model or arguments.report:
        checks.extend(golden_drift_checks(arguments.report))
    verdict = diagnose_drift(checks)

    if arguments.json:
        # Machine-readable result goes to stdout untouched so it can be piped
        # (e.g. `| jq .verdict`); all logging goes to stderr.
        sys.stdout.write(
            json.dumps(
                {
                    **verdict.model_dump(),
                    "checks": [check.model_dump() for check in checks],
                },
                indent=2,
            )
            + "\n"
        )
        logger.info("DRIFT VERDICT: %s", verdict.label)
    else:
        for check in checks:
            level = LOG_LEVELS[check.status]
            logger.log(
                level,
                "[%s] %s: %s",
                ICONS[check.status],
                check.name,
                check.detail,
            )
            if check.metrics:
                logger.log(level, "         %s", json.dumps(check.metrics))
        no_drift = verdict.verdict == ["no_drift"]
        logger.log(
            logging.INFO if no_drift else logging.ERROR,
            "DRIFT VERDICT: %s",
            verdict.label,
        )
        if verdict.suspected:
            logger.warning(
                "Suspected (warn level): %s", ", ".join(verdict.suspected)
            )
        if verdict.skipped:
            logger.info("Not evaluated: %s", ", ".join(verdict.skipped))
    sys.exit(verdict.exit_code)


if __name__ == "__main__":
    main()
