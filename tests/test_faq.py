import pytest

from app.faq import (
    FAQS,
    LEADERSHIP_FAQ,
    NOTICE_PERIOD_FAQ,
    PROFILE_FAQ,
    find_faq,
    normalize_question,
)


def test_question_normalization_ignores_case_and_punctuation() -> None:
    assert normalize_question("  HOW MUCH experience do you have?! ") == (
        "how much experience do you have"
    )


def test_known_question_is_answered_without_an_llm() -> None:
    answer = find_faq("How much experience do you have?")

    assert answer is not None
    assert "5.5 years" in answer.answer


def test_agentic_ai_question_uses_the_user_provided_profile() -> None:
    answer = find_faq(
        "Which agentic AI frameworks, models, and cloud platforms does he use?"
    )

    assert answer is not None
    assert "AWS Strands Agents" in answer.answer
    assert "Anthropic" in answer.answer
    assert "Vertex AI" in answer.answer


def test_security_and_computer_vision_questions_are_preanswered() -> None:
    security = find_faq("How does he secure and deploy AI agents?")
    vision = find_faq(
        "What multimodal AI and computer vision experience does he have?"
    )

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
        "Does he manage end-to-end pipelines?",
        "Does he understand integration layers?",
    ],
)
def test_profile_details_beyond_the_resume(question: str) -> None:
    answer = find_faq(question)

    assert answer is PROFILE_FAQ
    for detail in (
        "Forward Deployed Engineer",
        "MCP",
        "A2A",
        "CI/CD",
        "cyber security",
    ):
        assert detail in answer.answer
    assert "[S" not in answer.answer
    assert not answer.from_resume


@pytest.mark.parametrize(
    "question",
    ["How does he use CI/CD?", "What cyber security controls does he use?"],
)
def test_resume_backed_topics_are_not_hijacked_by_profile_notes(
    question: str,
) -> None:
    assert find_faq(question) is not PROFILE_FAQ


@pytest.mark.parametrize(
    "question",
    [
        "What tech lead and team management experience does Priyojit have?",
        "Has he managed teams?",
        "Has he led a team before?",
        "Does he have leadership experience?",
        "What is his team size?",
        "Does he know agile and sprint planning?",
        "Does he understand the RFP and RFQ process?",
    ],
)
def test_tech_lead_and_management_experience(question: str) -> None:
    answer = find_faq(question)

    assert answer is LEADERSHIP_FAQ
    for detail in (
        "1.5 years",
        "7 or more",
        "agile",
        "sprint planning",
        "RFP and RFQ",
    ):
        assert detail in answer.answer
    assert not answer.from_resume


@pytest.mark.parametrize(
    "question",
    [
        "Tell me about his Agentic RFP/RFQ intelligence system",
        "What AI initiatives does he lead?",
    ],
)
def test_resume_project_questions_still_reach_the_resume(
    question: str,
) -> None:
    assert find_faq(question) is None


@pytest.mark.parametrize(
    "question",
    [
        "Is he an FDE?",
        "Has he worked as an F.D.E.?",
        "Is he a forward-deployed engineer?",
        "Would he fit a Forward Deployed Engineer role?",
        "fde experience",
    ],
)
def test_fde_and_forward_deployed_engineer_are_the_same(question: str) -> None:
    assert find_faq(question) is PROFILE_FAQ


def test_system_prompt_treats_fde_and_forward_deployed_as_one_role() -> None:
    from pathlib import Path

    prompt = Path("prompts/resume_assistant.md").read_text(encoding="utf-8")

    assert '"FDE"' in prompt
    assert "Forward Deployed Engineer" in prompt
    assert "mean the same role" in prompt


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("whats his notise period", "NOTICE"),
        ("is he a foward deployed engneer", "PROFILE"),
        ("does he know agle and sprnt planing", "LEADERSHIP"),
        ("Wat are his skils?", "SKILLS"),
    ],
)
def test_misspelled_questions_still_match_stored_answers(
    question: str, expected: str
) -> None:
    targets = {
        "NOTICE": NOTICE_PERIOD_FAQ,
        "PROFILE": PROFILE_FAQ,
        "LEADERSHIP": LEADERSHIP_FAQ,
        "SKILLS": FAQS[2],
    }
    assert find_faq(question) is targets[expected]


def test_spelling_correction_keeps_unknown_words() -> None:
    from app.faq import correct_spelling

    assert correct_spelling("sumarize the resume") == "summarize the resume"
    assert (
        correct_spelling("What is the weather today?")
        == "what is the weather today"
    )


def test_misspelled_salary_question_is_deferred() -> None:
    from app.conversation import PERSONAL_TOPIC_ANSWER, personal_topic_response

    assert (
        personal_topic_response("what is his salery?") == PERSONAL_TOPIC_ANSWER
    )


def test_faq_prompt_section_lists_every_stored_answer() -> None:
    from app.agent import load_resume_system_prompt
    from app.faq import PROFILE_NOTE_IDS, faq_prompt_section

    section = faq_prompt_section()
    for item in FAQS:
        assert item.question in section
    for note_id in PROFILE_NOTE_IDS:
        assert f"[{note_id}]" in section
    assert "60 days" in section
    assert (
        "[S1]" not in section
    )  # resume answers must still be cited from search
    assert load_resume_system_prompt().endswith(section)


@pytest.mark.parametrize(
    "question",
    [
        "Can I get his resume?",
        "send me the CV",
        "resume link",
        "Can you share your resume?",
        "I need a copy of the resume",
        "resume",
    ],
)
def test_resume_requests_get_the_download_link_and_summary(
    question: str,
) -> None:
    from app.faq import RESUME_DOWNLOAD_FAQ, RESUME_SUMMARY_FAQ

    answer = find_faq(question)

    assert answer is RESUME_DOWNLOAD_FAQ
    assert "](/api/resume/download)" in answer.answer
    assert RESUME_SUMMARY_FAQ.answer in answer.answer
    assert answer.answer.index("/api/resume/download") < answer.answer.index(
        "Senior AI Engineer"
    )


@pytest.mark.parametrize(
    "question",
    [
        "Summarize the resume",
        "give me a summary of the resume",
        "Is the resume up to date?",
    ],
)
def test_other_resume_questions_do_not_get_the_download_answer(
    question: str,
) -> None:
    from app.faq import RESUME_DOWNLOAD_FAQ

    assert find_faq(question) is not RESUME_DOWNLOAD_FAQ


# Domains: the home page cards and the stored answer must list the same
# domains, including the ones the resume doesn't cover (finance and the
# security work).


def _domain_cards() -> list[tuple[str, str]]:
    import re
    from html import unescape
    from pathlib import Path

    html = (
        Path(__file__)
        .resolve()
        .parents[1]
        .joinpath("templates/index.html")
        .read_text(encoding="utf-8")
    )
    cards = re.findall(
        r'<article class="domain-card".*?</article>', html, re.DOTALL
    )
    return [
        (unescape(re.search(r"<h4>(.*?)</h4>", card).group(1)), card)
        for card in cards
    ]


def test_every_domain_card_has_a_symbol_and_is_in_the_stored_answer() -> None:
    from app.faq import DOMAINS_FAQ

    cards = _domain_cards()
    titles = [title for title, _card in cards]
    assert len(cards) == 9
    for expected in (
        "Financial services",
        "AI red teaming",
        "Cyber security",
        "Web penetration testing",
    ):
        assert expected in titles
    for title, card in cards:
        assert 'class="domain-symbol"' in card and "<svg" in card, title
        assert f"**{title}:**" in DOMAINS_FAQ.answer, title
    assert DOMAINS_FAQ.answer.count("\n- **") == len(cards)


@pytest.mark.parametrize(
    "question",
    [
        "Which domains has he worked in?",
        "What industries has Priyojit worked in?",
        "does he have domain experience",
        "Has he worked in the finance domain?",
        "Any fintech or banking experience?",
        "Has he done red teaming?",
        "Does he know cyber security?",
        "Has he done web penetration testing?",
        "is he into pen testing",
        "wat domians has he workd in",
        "finansial",
        "has he worked in finance",
        "does he know finanace",
        "Any financial background?",
    ],
)
def test_domain_questions_get_the_stored_domains_answer(question: str) -> None:
    from app.faq import DOMAINS_FAQ

    answer = find_faq(question)

    assert answer is DOMAINS_FAQ
    assert (
        not answer.from_resume
    )  # answered from the note, never cited to the resume
    assert "Web penetration testing" in answer.answer


@pytest.mark.parametrize(
    "question",
    [
        "How does he secure and deploy AI agents?",
        "Which industry certifications does he have?",
        "What are his financial expectations?",
        "what is his finansial package",
    ],
)
def test_domain_answer_does_not_take_over_other_questions(
    question: str,
) -> None:
    from app.faq import DOMAINS_FAQ

    assert find_faq(question) is not DOMAINS_FAQ


def test_system_prompt_carries_the_domains_note() -> None:
    from app.agent import load_resume_system_prompt
    from app.faq import DOMAINS_FAQ, PROFILE_NOTE_IDS

    note_id = next(
        key for key, item in PROFILE_NOTE_IDS.items() if item is DOMAINS_FAQ
    )
    prompt = load_resume_system_prompt()
    assert f"[{note_id}] Q: {DOMAINS_FAQ.question}" in prompt
    for domain in ("Financial services", "AI red teaming", "Cyber security"):
        assert domain in prompt


@pytest.mark.parametrize(
    "question",
    [
        "Does he know Microsoft AI Foundry?",
        "Has he used Azure AI Foundry?",
        "microsoft foundry experience",
        "does he know foundy",  # misspelled
    ],
)
def test_foundry_questions_get_the_stored_note(question: str) -> None:
    from app.agent import load_resume_system_prompt
    from app.faq import FOUNDRY_FAQ

    answer = find_faq(question)

    assert answer is FOUNDRY_FAQ
    assert not answer.from_resume
    assert FOUNDRY_FAQ.question in load_resume_system_prompt()


def test_foundry_is_shown_with_the_other_platforms() -> None:
    from pathlib import Path

    html = (
        Path(__file__)
        .resolve()
        .parents[1]
        .joinpath("templates/index.html")
        .read_text(encoding="utf-8")
    )
    assert "<span>Microsoft Foundry</span>" in html
    assert '"Microsoft Foundry"' in html  # structured data knowsAbout


@pytest.mark.parametrize(
    "question",
    [
        # Resume domains, asked as industries, with and without typos.
        "has he worked in construction",
        "constrution",
        "infrastucture projects",
        "built enviroment",
        "oil and gas",
        "oil & gas industry",
        "petrolium industry",
        "procurment",
        "has he worked on tenders",
        "software delivery domain",
        "healthcare industry",
        # Security domains.
        "red-teaming",
        "red temaing experience",
        "adversarial testing",
        "jailbreak testing",
        "cyber secuirty",
        "cybr security",
        "penetraton testing",
        "web penetration tesing",
        "web pentest",
        "ethical hacking",
        "vulnerability assesment",
        "web app security",
        "owasp",
    ],
)
def test_every_domain_is_found_even_when_misspelled(question: str) -> None:
    from app.faq import DOMAINS_FAQ

    assert find_faq(question) is DOMAINS_FAQ


@pytest.mark.parametrize(
    "question",
    [
        "microsft foundry",
        "azur ai foundry",
        "foundary",
        "ai foundy",
        "azure foundry",
    ],
)
def test_misspelled_foundry_questions_get_the_foundry_note(
    question: str,
) -> None:
    from app.faq import FOUNDRY_FAQ

    assert find_faq(question) is FOUNDRY_FAQ


@pytest.mark.parametrize(
    "question",
    [
        # Project questions keep their cited resume answers from the agent.
        "Tell me about the SDLC accelerator",
        "What computer vision experience does he have?",
        "document intelligence",
        "enterprise knowledge chatbot",
        # Other stored answers keep matching.
        "what is his notice period",
        "Does he know agile and sprint planning?",
        "what are his skills",
    ],
)
def test_project_and_other_questions_are_not_taken_by_domains(
    question: str,
) -> None:
    from app.faq import DOMAINS_FAQ

    assert find_faq(question) is not DOMAINS_FAQ


@pytest.mark.parametrize(
    "question",
    [
        "What is MRR?",
        "does he know mean reciprocal rank",
        "explain precision@k and recall@k",
        "precision at k",
        "what is context relevancy",
        "what is faithfulness in RAG",
        "how do you measure groundedness",
        "how does he evaluate RAG systems",
        "rag evaluation metrics",
        "faithfulnes",  # misspelled
        "groundednes",
    ],
)
def test_evaluation_metric_questions_get_the_metrics_note(
    question: str,
) -> None:
    from app.faq import EVALUATION_METRICS_FAQ

    assert find_faq(question) is EVALUATION_METRICS_FAQ


def test_metrics_note_explains_every_metric_and_is_in_the_prompt() -> None:
    from app.agent import load_resume_system_prompt
    from app.faq import EVALUATION_METRICS_FAQ, PROFILE_NOTE_IDS

    assert not EVALUATION_METRICS_FAQ.from_resume
    for metric in (
        "Precision@K",
        "Recall@K",
        "MRR",
        "Context relevancy",
        "Faithfulness",
        "Groundedness",
    ):
        assert metric in EVALUATION_METRICS_FAQ.answer
    note_id = next(
        key
        for key, item in PROFILE_NOTE_IDS.items()
        if item is EVALUATION_METRICS_FAQ
    )
    assert note_id == "P6"  # added last: earlier note ids are unchanged
    assert (
        f"[{note_id}] Q: {EVALUATION_METRICS_FAQ.question}"
        in load_resume_system_prompt()
    )
