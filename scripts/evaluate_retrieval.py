"""Precision@K, Recall@K and MRR of the vector DB (and hybrid) on curated FAQ
labels.

    uv run python -m scripts.evaluate_retrieval          # K=5

Uses one embedding call per FAQ question and no LLM calls.
"""

import argparse
import logging
from statistics import fmean

from app.embeddings import OpenRouterEmbeddings
from app.evaluation import retrieval_metrics_at_k
from app.faq import FAQS
from app.logging_config import configure_logging
from app.retrieval import HybridRetriever
from app.settings import Settings
from app.usage import key_pool

logger = logging.getLogger(__name__)


def evaluate_faq_retrieval(k: int = 5) -> dict[str, dict[str, float] | int]:
    if k <= 0:
        raise ValueError("K must be a positive integer.")
    settings = Settings()
    embeddings = OpenRouterEmbeddings(
        key_pool=key_pool(settings),
        model=settings.embedding_model,
        site_url=settings.public_base_url,
        site_name="Resume assistant evaluation",
        dimension=settings.embedding_dimension,
        max_retries=settings.embedding_max_retries,
    )
    retriever = HybridRetriever(settings, embeddings)
    scores: dict[str, list[dict[str, float | int]]] = {
        "vector_db": [],
        "hybrid": [],
    }
    for faq in FAQS:
        vector = embeddings.embed_query(faq.question)
        relevant = set(faq.source_pages)
        scores["vector_db"].append(
            retrieval_metrics_at_k(
                retriever.vector_search(
                    faq.question, limit=k, query_vector=vector
                ),
                relevant,
                k,
            )
        )
        scores["hybrid"].append(
            retrieval_metrics_at_k(
                retriever.search(faq.question, limit=k, query_vector=vector),
                relevant,
                k,
            )
        )
    report: dict[str, dict[str, float] | int] = {"queries": len(FAQS), "k": k}
    for source, rows in scores.items():
        report[source] = {
            f"precision_at_{k}": fmean(
                row[f"precision_at_{k}"] for row in rows
            ),
            f"recall_at_{k}": fmean(row[f"recall_at_{k}"] for row in rows),
            "mrr": fmean(row["reciprocal_rank"] for row in rows),
            f"hit_rate_at_{k}": fmean(row[f"hit_at_{k}"] for row in rows),
        }
    return report


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--k", type=int, default=5, help="ranking cutoff (default: 5)"
    )
    args = parser.parse_args()
    report = evaluate_faq_retrieval(args.k)
    k = report["k"]
    logger.info(f"FAQ queries={report['queries']} K={k}")
    for source in ("vector_db", "hybrid"):
        metrics = report[source]
        if not isinstance(metrics, dict):  # "queries" and "k" are the ints
            continue
        logger.info(
            f"  {source:9} Precision@{k}={metrics[f'precision_at_{k}']:.3f} "
            f"Recall@{k}={metrics[f'recall_at_{k}']:.3f} "
            f"MRR={metrics['mrr']:.3f} "
            f"Hit@{k}={metrics[f'hit_rate_at_{k}']:.3f}"
        )


if __name__ == "__main__":
    main()
