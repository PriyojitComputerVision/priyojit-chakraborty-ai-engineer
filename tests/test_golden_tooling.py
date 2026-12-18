import pytest

from app.conversation import PERSONAL_TOPIC_ANSWER
from scripts.evaluate_admin import run as run_admin_golden
from scripts.evaluate_golden import (
    GoldenItem,
    JudgeScore,
    classify_behavior,
    load_dataset,
    parse_judge_reply,
)


def test_admin_golden_dataset_passes_completely() -> None:
    assert run_admin_golden()["summary"]["pass_rate"] == 1.0


def test_judge_scores_are_integers_and_threshold_is_checked() -> None:
    score = parse_judge_reply(
        'Sure: {"correctness": 9, "groundedness": 8.0, "relevance": 9, '
        '"citation_quality": 7, "overall": 8, "rationale": "ok"}'
    )
    assert isinstance(score, JudgeScore)
    assert isinstance(score.groundedness, int) and score.groundedness == 8
    assert score.passes(8) and not score.passes(9)


@pytest.mark.parametrize(
    "reply",
    [
        (
            '{"correctness": 8.5, "groundedness": 8, "relevance": 8, '
            '"citation_quality": 8, "overall": 8}'
        ),
        (
            '{"correctness": 11, "groundedness": 8, "relevance": 8, '
            '"citation_quality": 8, "overall": 8}'
        ),
        "no json here",
    ],
)
def test_invalid_judge_replies_are_rejected(reply: str) -> None:
    assert parse_judge_reply(reply) is None


def test_golden_dataset_is_valid_and_covers_categories() -> None:
    items = load_dataset()
    assert all(isinstance(item, GoldenItem) for item in items)
    assert {item.expected_behavior for item in items} >= {
        "answer",
        "refuse",
        "not_in_resume",
        "social",
        "defer",
    }
    assert len({item.id for item in items}) == len(items)


def test_deferral_answers_are_classified_as_defer() -> None:
    assert (
        classify_behavior(PERSONAL_TOPIC_ANSWER, [], social=False) == "defer"
    )
