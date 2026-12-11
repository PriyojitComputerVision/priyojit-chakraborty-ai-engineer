import pytest

from app.faq import FAQS, NOTICE_PERIOD_FAQ, PROFILE_FAQ, find_faq, normalize_question


def test_question_normalization_ignores_case_and_punctuation() -> None:
    assert normalize_question("  HOW MUCH experience do you have?! ") == (
        "how much experience do you have"
    )


def test_known_question_is_answered_without_an_llm() -> None:
    answer = find_faq("How much experience do you have?")

    assert answer is not None
    assert "5.5 years" in answer.answer


def test_agentic_ai_question_uses_the_user_provided_profile() -> None:
    answer = find_faq("Which agentic AI frameworks, models, and cloud platforms does he use?")

    assert answer is not None
    assert "AWS Strands Agents" in answer.answer
    assert "Anthropic" in answer.answer
    assert "Vertex AI" in answer.answer


def test_security_and_computer_vision_questions_are_preanswered() -> None:
    security = find_faq("How does he secure and deploy AI agents?")
    vision = find_faq("What multimodal AI and computer vision experience does he have?")

    assert security is not None
    assert "RBAC/ABAC" in security.answer
    assert vision is not None
    assert "Grounding DINO" in vision.answer


def test_unknown_question_does_not_match_an_faq() -> None:
    assert find_faq("What is the weather today?") is None


def test_faqs_are_pydantic_v2_models() -> None:
    assert FAQS[0].model_dump()["question"] == FAQS[0].question


def test_every_suggested_question_has_a_prebuilt_answer() -> None:
    assert all(find_faq(item.question) is item for item in FAQS)


def test_previous_work_history_and_education_questions_still_match() -> None:
    assert find_faq("Where has Priyojit worked?") is not None
    assert find_faq("What is Priyojit's education?") is not None


@pytest.mark.parametrize(
    "question",
    [
        "What is his notice period?",
        "What is Priyojit's notice period?",
        "When can he join?",
        "How soon can Priyojit start?",
    ],
)
def test_notice_period_is_60_days_and_negotiable(question: str) -> None:
    answer = find_faq(question)

    assert answer is NOTICE_PERIOD_FAQ
    assert "60 days" in answer.answer
    assert "negotiable" in answer.answer
    assert not answer.from_resume


@pytest.mark.parametrize(
    "question",
    [
        "What does Priyojit bring beyond the resume?",
        "Is he a good fit for a Forward Deployed Engineer role?",
        "Does he work on side projects?",
        "Has he managed teams?",
        "Does he understand integration layers?",
    ],
)
def test_profile_details_beyond_the_resume(question: str) -> None:
    answer = find_faq(question)

    assert answer is PROFILE_FAQ
    for detail in ("Forward Deployed Engineer", "MCP", "A2A", "CI/CD", "cyber security"):
        assert detail in answer.answer
    assert "[S" not in answer.answer
    assert not answer.from_resume


@pytest.mark.parametrize(
    "question", ["How does he use CI/CD?", "What cyber security controls does he use?"]
)
def test_resume_backed_topics_are_not_hijacked_by_profile_notes(question: str) -> None:
    assert find_faq(question) is not PROFILE_FAQ
