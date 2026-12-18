from collections.abc import Mapping, Sequence
from typing import Any


def ranking_metrics(
    results: Sequence[Mapping[str, Any]],
    relevant_pages: set[int],
    k: int = 5,
) -> dict[str, float]:
    if k <= 0:
        raise ValueError("K must be a positive integer.")

    ranked_pages: list[int] = []
    seen_pages: set[int] = set()
    for result in results:
        metadata = result.get("metadata")
        page = metadata.get("page") if isinstance(metadata, Mapping) else None
        if isinstance(page, int) and not isinstance(page, bool):
            page_number = page
        elif isinstance(page, str) and page.isdecimal():
            page_number = int(page)
        else:
            continue
        if page_number not in seen_pages:
            ranked_pages.append(page_number)
            seen_pages.add(page_number)
        if len(ranked_pages) == k:
            break

    top_pages = ranked_pages[:k]
    relevant_found = sum(page in relevant_pages for page in top_pages)
    first_relevant_rank = next(
        (
            rank
            for rank, page in enumerate(top_pages, start=1)
            if page in relevant_pages
        ),
        None,
    )
    return {
        "precision_at_k": relevant_found / k,
        "recall_at_k": relevant_found / len(relevant_pages)
        if relevant_pages
        else 0.0,
        "reciprocal_rank": 1 / first_relevant_rank
        if first_relevant_rank
        else 0.0,
    }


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
    first_rank = next(
        (
            rank
            for rank, relevant in enumerate(relevant_flags, start=1)
            if relevant
        ),
        None,
    )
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
