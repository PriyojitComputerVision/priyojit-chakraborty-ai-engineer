import pytest

from app.evaluation import ranking_metrics


def test_ranking_metrics_use_unique_relevant_pages() -> None:
    results = [
        {"metadata": {"page": 1}},
        {"metadata": {"page": 1}},
        {"metadata": {"page": 2}},
        {"metadata": {"page": 3}},
    ]

    metrics = ranking_metrics(results, relevant_pages={2, 3}, k=2)

    assert metrics == {
        "precision_at_k": 0.5,
        "recall_at_k": 0.5,
        "reciprocal_rank": 0.5,
    }


def test_ranking_metrics_require_positive_k() -> None:
    with pytest.raises(ValueError, match="positive"):
        ranking_metrics([], relevant_pages={1}, k=0)
