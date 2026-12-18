import pytest

from app.drift import (
    classify_distribution_shift,
    compare_to_baseline,
    ks_statistic,
    population_stability_index,
)


def test_psi_is_near_zero_for_identical_distributions() -> None:
    values = [index / 100 for index in range(100)]
    assert population_stability_index(values, values) == pytest.approx(
        0.0, abs=1e-9
    )


def test_psi_detects_a_shifted_distribution() -> None:
    reference = [0.5 + index / 1000 for index in range(100)]
    shifted = [0.2 + index / 1000 for index in range(100)]
    assert population_stability_index(reference, shifted) > 0.25


def test_ks_statistic_bounds() -> None:
    assert ks_statistic([1, 2, 3], [1, 2, 3]) == 0.0
    assert ks_statistic([1, 2, 3], [10, 11, 12]) == 1.0


def test_distribution_shift_needs_enough_samples() -> None:
    assert (
        classify_distribution_shift([0.5] * 30, [0.5] * 3, "q").status
        == "skipped"
    )


def test_distribution_shift_alerts_on_major_shift() -> None:
    reference = [0.5 + index / 1000 for index in range(50)]
    current = [0.1 + index / 1000 for index in range(50)]
    assert (
        classify_distribution_shift(reference, current, "q").status == "alert"
    )


def test_baseline_comparison_flags_only_regressions_beyond_tolerance() -> None:
    baseline = {"pass_rate": 0.9, "mrr": 0.8}
    assert (
        compare_to_baseline({"pass_rate": 0.85, "mrr": 0.95}, baseline).status
        == "ok"
    )
    regressed = compare_to_baseline({"pass_rate": 0.6, "mrr": 0.8}, baseline)
    assert regressed.status == "alert"
    assert "pass_rate" in regressed.detail
