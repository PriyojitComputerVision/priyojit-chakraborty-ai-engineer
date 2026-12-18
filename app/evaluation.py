from collections.abc import Mapping, Sequence
from typing import Any


def ranking_metrics(
    results: Sequence[Mapping[str, Any]],
    relevant_pages: set[int],
    k: int = 5,
) -> dict[str, float]:
    if k <= 0:
        raise ValueError("K must be a positive integer.")

    top_pages = _distinct_pages(results, k)
    relevant_flags = [page in relevant_pages for page in top_pages]
    relevant_found = sum(relevant_flags)
    first_relevant_rank = _first_rank(relevant_flags)
    return {
        "precision_at_k": relevant_found / k,
        "recall_at_k": relevant_found / len(relevant_pages)
        if relevant_pages
        else 0.0,
        "reciprocal_rank": 1 / first_relevant_rank
        if first_relevant_rank
        else 0.0,
    }


def _distinct_pages(results: Sequence[Mapping[str, Any]], k: int) -> list[int]:
    """The first k distinct pages in rank order; results without a page are
    skipped."""
    ranked_pages: list[int] = []
    for result in results:
        page = _page_of(result)
        if page is not None and page not in ranked_pages:
            ranked_pages.append(page)
        if len(ranked_pages) == k:
            break
    return ranked_pages


def _first_rank(relevant_flags: Sequence[bool]) -> int | None:
    """The 1-based rank of the first relevant result, or None."""
    return next(
        (
            rank
            for rank, relevant in enumerate(relevant_flags, start=1)
            if relevant
        ),
        None,
    )


def _page_of(result: Mapping[str, Any]) -> int | None:
    metadata = result.get("metadata")
    page = metadata.get("page") if isinstance(metadata, Mapping) else None
    if isinstance(page, int) and not isinstance(page, bool):
        return page
    if isinstance(page, str) and page.isdecimal():
        return int(page)
    return None


def retrieval_metrics_at_k(
    results: Sequence[Mapping[str, Any]],
    relevant_pages: set[int],
    k: int = 5,
) -> dict[str, float | int]:
    """Chunk-level Precision@K, Recall@K, reciprocal rank and Hit@K.

    A retrieved chunk is relevant when its page is a labelled relevant page.

    * Precision@K = relevant chunks in the top K / chunks returned in the top
      K. The denominator is min(K, returned) because the resume index can hold
      fewer than K chunks; dividing by K would cap precision below 1 for a
      perfect run.
    * Recall@K = labelled relevant pages covered by the top K / labelled pages.
    * Reciprocal rank = 1 / rank of the first relevant chunk (0 if none); its
      mean over queries is MRR.
    """
    if k <= 0:
        raise ValueError("K must be a positive integer.")
    if not relevant_pages:
        raise ValueError("Retrieval metrics need at least one relevant page.")
    pages = [_page_of(result) for result in results[:k]]
    relevant_flags = [page in relevant_pages for page in pages]
    first_rank = _first_rank(relevant_flags)
    covered = {page for page in pages if page in relevant_pages}
    return {
        f"precision_at_{k}": (
            sum(relevant_flags) / len(pages) if pages else 0.0
        ),
        f"recall_at_{k}": len(covered) / len(relevant_pages),
        "reciprocal_rank": 1 / first_rank if first_rank else 0.0,
        f"hit_at_{k}": 1 if first_rank else 0,
        "returned": len(pages),
    }
