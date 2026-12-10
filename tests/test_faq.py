from app.faq import FAQS, find_faq, normalize_question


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
