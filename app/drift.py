"""Data- and model-drift checks for the resume assistant.

Data drift
    * Index freshness: the indexed chunks must come from the current resume PDF
      (an empty or stale index makes every question look out of scope).
    * Embedding drift: re-embedding the stored chunks must reproduce the stored
      vectors; a silent provider-side model change shows up as low cosine.
    * Query drift: the distribution of production top-similarity scores (stored
      as numbers in audit events, never question text) is compared with the
      golden baseline using PSI and the Kolmogorov-Smirnov statistic.

Model drift
    * The golden-dataset evaluation is compared with a saved baseline; metric
      drops beyond tolerance are reported as regressions.
"""

import hashlib
import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import psycopg
from pgvector.psycopg import register_vector
from pydantic import BaseModel, Field, computed_field

from app.settings import Settings
from app.sql_guard import guarded_execute

PSI_WARN = 0.1
PSI_ALERT = 0.25
# LLM answer quality on the golden set -> model drift.
MODEL_METRIC_TOLERANCES: dict[str, float] = {
    "pass_rate": 0.10,  # nosec B105 - metric name, not a password
    "answer_accuracy": 0.10,
    "decline_accuracy": 0.10,
    "citation_validity": 0.10,
    "judge_pass_rate": 0.10,  # nosec B105 - metric name, not a password
    "judge_mean_overall": 1.0,  # integer 1-10 scale
}
# Raw vector-DB ranking on the golden set -> embedding drift.
RETRIEVAL_METRIC_TOLERANCES: dict[str, float] = {
    "vector_db_precision_at_5": 0.10,
    "vector_db_recall_at_5": 0.10,
    "vector_db_mrr": 0.10,
    "vector_db_hit_rate_at_5": 0.10,
}
DEFAULT_METRIC_TOLERANCES = MODEL_METRIC_TOLERANCES

DriftType = Literal["embedding_drift", "data_drift", "model_drift"]
# Which kind of drift each check is evidence for.
CHECK_DRIFT_TYPE: dict[str, DriftType] = {
    "embedding_model": "embedding_drift",
    "retrieval_quality": "embedding_drift",
    "index_freshness": "data_drift",
    "query_similarity": "data_drift",
    "production_outcomes": "data_drift",
    "model_quality": "model_drift",
}


class DriftCheck(BaseModel):
    name: str
    status: str = Field(pattern=r"^(ok|warn|alert|skipped)$")
    detail: str
    metrics: dict[str, Any] = Field(default_factory=dict)


def population_stability_index(
    reference: Sequence[float],
    current: Sequence[float],
    bins: int = 10,
    epsilon: float = 1e-4,
) -> float:
    """PSI over reference-quantile bins (<0.1 stable, 0.1-0.25 moderate, >0.25
    major).
    """
    if not reference or not current:
        raise ValueError("PSI needs non-empty reference and current samples.")
    if bins < 2:
        raise ValueError("PSI needs at least two bins.")
    ordered = sorted(reference)
    edges = sorted(
        {
            ordered[min(len(ordered) - 1, int(len(ordered) * index / bins))]
            for index in range(1, bins)
        }
    )

    def proportions(values: Sequence[float]) -> list[float]:
        counts = [0] * (len(edges) + 1)
        for value in values:
            counts[bisect_right(edges, value)] += 1
        return [max(count / len(values), epsilon) for count in counts]

    expected = proportions(reference)
    actual = proportions(current)
    return sum(
        (observed - baseline) * math.log(observed / baseline)
        for baseline, observed in zip(expected, actual, strict=True)
    )


def ks_statistic(
    reference: Sequence[float], current: Sequence[float]
) -> float:
    """Two-sample Kolmogorov-Smirnov D statistic (max CDF distance)."""
    if not reference or not current:
        raise ValueError("KS needs non-empty reference and current samples.")
    left, right = sorted(reference), sorted(current)
    distance = 0.0
    for value in sorted(set(left) | set(right)):
        distance = max(
            distance,
            abs(
                bisect_right(left, value) / len(left)
                - bisect_right(right, value) / len(right)
            ),
        )
    return distance


def compare_to_baseline(
    current: Mapping[str, float],
    baseline: Mapping[str, float],
    tolerances: Mapping[str, float] = DEFAULT_METRIC_TOLERANCES,
    name: str = "model_quality",
) -> DriftCheck:
    """Flag metrics that fell further below the baseline than allowed."""
    regressions: dict[str, dict[str, float]] = {}
    compared: dict[str, dict[str, float]] = {}
    for metric, tolerance in tolerances.items():
        if current.get(metric) is None or baseline.get(metric) is None:
            continue
        delta = float(current[metric]) - float(baseline[metric])
        compared[metric] = {
            "baseline": float(baseline[metric]),
            "current": float(current[metric]),
            "delta": round(delta, 4),
        }
        if delta < -tolerance:
            regressions[metric] = compared[metric]
    if not compared:
        return DriftCheck(
            name=name, status="skipped", detail="No comparable metrics."
        )
    if regressions:
        return DriftCheck(
            name=name,
            status="alert",
            detail="Regressed beyond tolerance: "
            + ", ".join(sorted(regressions)),
            metrics=compared,
        )
    return DriftCheck(
        name=name,
        status="ok",
        detail="All golden metrics within tolerance of the baseline.",
        metrics=compared,
    )


def classify_distribution_shift(
    reference: Sequence[float],
    current: Sequence[float],
    name: str,
    min_samples: int = 20,
) -> DriftCheck:
    if len(current) < min_samples or len(reference) < 2:
        return DriftCheck(
            name=name,
            status="skipped",
            detail=f"Need at least {min_samples} production samples; have "
            f"{len(current)}.",
            metrics={"samples": len(current)},
        )
    psi = population_stability_index(reference, current)
    ks = ks_statistic(reference, current)
    status = "alert" if psi > PSI_ALERT else "warn" if psi > PSI_WARN else "ok"
    return DriftCheck(
        name=name,
        status=status,
        detail=f"PSI={psi:.3f}, KS={ks:.3f} over {len(current)} production "
        "samples.",
        metrics={
            "psi": round(psi, 4),
            "ks": round(ks, 4),
            "samples": len(current),
            "reference_mean": round(sum(reference) / len(reference), 4),
            "current_mean": round(sum(current) / len(current), 4),
        },
    )


def check_index_freshness(settings: Settings) -> DriftCheck:
    pdf_hash = hashlib.sha256(
        settings.resume_pdf_path.read_bytes()
    ).hexdigest()
    with psycopg.connect(settings.database_url) as connection:
        rows = guarded_execute(
            connection,
            """
            SELECT metadata->>'document_sha256', count(*)
            FROM resume_chunks GROUP BY 1
            """,
        ).fetchall()
    total = sum(count for _, count in rows)
    if total == 0:
        return DriftCheck(
            name="index_freshness",
            status="alert",
            detail="resume_chunks is empty; run `uv run python -m "
            "app.ingest`.",
        )
    hashes = {digest for digest, _ in rows}
    if hashes != {pdf_hash}:
        return DriftCheck(
            name="index_freshness",
            status="alert",
            detail="Indexed chunks do not match the current resume PDF; "
            "re-ingest.",
            metrics={"chunks": total, "indexed_versions": len(hashes)},
        )
    return DriftCheck(
        name="index_freshness",
        status="ok",
        detail=f"{total} chunks indexed from the current PDF.",
        metrics={"chunks": total},
    )


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(
        sum(b * b for b in right)
    )
    return dot / norm if norm else 0.0


def check_embedding_drift(
    settings: Settings,
    embeddings: Any,
    warn_below: float = 0.995,
    alert_below: float = 0.98,
) -> DriftCheck:
    with psycopg.connect(settings.database_url) as connection:
        register_vector(connection)
        rows = guarded_execute(
            connection,
            "SELECT content, embedding FROM resume_chunks ORDER BY id",
        ).fetchall()
    if not rows:
        return DriftCheck(
            name="embedding_model",
            status="skipped",
            detail="No indexed chunks.",
        )
    fresh = embeddings.embed_documents([content for content, _ in rows])
    similarities = [
        _cosine(list(stored.to_list()), vector)
        for (_, stored), vector in zip(rows, fresh, strict=True)
    ]
    minimum = min(similarities)
    status = (
        "alert"
        if minimum < alert_below
        else "warn"
        if minimum < warn_below
        else "ok"
    )
    return DriftCheck(
        name="embedding_model",
        status=status,
        detail=(
            f"Re-embedded {len(rows)} chunks; min cosine to stored vectors "
            f"{minimum:.4f}. Low values mean the embedding model changed: "
            "re-ingest."
        ),
        metrics={
            "min_cosine": round(minimum, 5),
            "mean_cosine": round(sum(similarities) / len(similarities), 5),
        },
    )


def production_similarity_scores(
    settings: Settings, days: int = 7
) -> list[float]:
    with psycopg.connect(settings.database_url) as connection:
        rows = guarded_execute(
            connection,
            """
            SELECT (details->>'max_similarity')::float
            FROM audit_events
            WHERE action = 'resume_chat'
              AND details ? 'max_similarity'
              AND occurred_at >= now() - (%s * interval '1 day')
            """,
            (days,),
        ).fetchall()
    return [float(value) for (value,) in rows if value is not None]


def production_outcome_rates(
    settings: Settings, days: int = 7
) -> dict[str, float]:
    with psycopg.connect(settings.database_url) as connection:
        rows = guarded_execute(
            connection,
            """
            SELECT outcome,
                   count(*),
                   count(*) FILTER (WHERE details->>'unsupported' = 'true')
            FROM audit_events
            WHERE action = 'resume_chat'
              AND occurred_at >= now() - (%s * interval '1 day')
            GROUP BY outcome
            """,
            (days,),
        ).fetchall()
    total = sum(count for _, count, _ in rows)
    if total == 0:
        return {"turns": 0}
    by_outcome = {outcome: count for outcome, count, _ in rows}
    unsupported = sum(flagged for _, _, flagged in rows)
    answered = by_outcome.get("agent_answered", 0)
    return {
        "turns": total,
        "out_of_scope_rate": round(
            by_outcome.get("out_of_scope_refused", 0) / total, 4
        ),
        "service_error_rate": round(
            by_outcome.get("service_error", 0) / total, 4
        ),
        "unsupported_answer_rate": round(unsupported / answered, 4)
        if answered
        else 0.0,
    }


# Exit-code bits per drift type, so CI can tell *which* drift happened.
# 0 = no drift; combinations add up (20 = embedding + model drift).
# 1 (crash) and 2 (argparse usage error) stay free for Python itself.
DRIFT_EXIT_BITS: dict[str, int] = {
    "embedding_drift": 4,
    "data_drift": 8,
    "model_drift": 16,
}


class DriftVerdict(BaseModel):
    """One answer to "is there drift, and what kind?"."""

    verdict: list[
        str
    ]  # e.g. ["embedding_drift", "model_drift"] or ["no_drift"]
    suspected: list[str] = Field(default_factory=list)  # warn-level only
    reasons: dict[str, list[str]] = Field(default_factory=dict)
    skipped: list[str] = Field(default_factory=list)

    # mypy doesn't model a decorator over @property; this is pydantic's
    # documented pattern for computed fields, so the check is silenced for
    # these two only.
    @computed_field  # type: ignore[prop-decorator]
    @property
    def label(self) -> str:
        return " + ".join(
            item.replace("_", " ").upper() for item in self.verdict
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def exit_code(self) -> int:
        return sum(DRIFT_EXIT_BITS.get(kind, 0) for kind in self.verdict)


def _sort_checks(
    checks: Sequence[DriftCheck],
) -> tuple[list[str], list[tuple[DriftCheck, str]]]:
    """The names of skipped checks, and the alert or warn checks with the
    drift type each points to. Checks with no drift type are left out."""
    skipped: list[str] = []
    flagged: list[tuple[DriftCheck, str]] = []
    for check in checks:
        drift_type = CHECK_DRIFT_TYPE.get(check.name)
        if drift_type is None:
            continue
        if check.status == "skipped":
            skipped.append(check.name)
        elif check.status in {"alert", "warn"}:
            flagged.append((check, drift_type))
    return skipped, flagged


def diagnose_drift(checks: Sequence[DriftCheck]) -> DriftVerdict:
    """Collapse individual checks into embedding / data / model drift or no
    drift.

    An "alert" check puts its drift type in the verdict; a "warn" check only
    lists it as suspected. The order is fixed so the output is stable.
    """
    order: tuple[DriftType, ...] = (
        "embedding_drift",
        "data_drift",
        "model_drift",
    )
    detected: set[str] = set()
    suspected: set[str] = set()
    reasons: dict[str, list[str]] = {}
    skipped, flagged = _sort_checks(checks)
    for check, drift_type in flagged:
        (detected if check.status == "alert" else suspected).add(drift_type)
        reasons.setdefault(drift_type, []).append(
            f"{check.name}: {check.detail}"
        )
    return DriftVerdict(
        verdict=[kind for kind in order if kind in detected] or ["no_drift"],
        suspected=[kind for kind in order if kind in suspected - detected],
        reasons=reasons,
        skipped=skipped,
    )
