from types import SimpleNamespace

import pytest

from app.conversation import (
    OVERVIEW_AGENT_QUESTION,
    agent_question,
    is_conversation_summary_request,
    is_resume_overview_request,
    is_resume_summary_request,
    prepare_conversational_message,
    summarize_conversation,
)


@pytest.mark.parametrize(
    ("question", "expected_fragment"),
    [
        ("Hi!", "Hi!"),
        ("Good morning", "Good morning!"),
        ("How are you?", "thanks for asking"),
        ("Thanks!", "You're welcome!"),
        ("Bye", "Thanks for stopping by"),
    ],
)
def test_social_messages_get_a_natural_reply(
    question: str,
    expected_fragment: str,
) -> None:
    _, response = prepare_conversational_message(question)

    assert response is not None
    assert expected_fragment in response


def test_greeting_prefix_is_removed_from_a_resume_question() -> None:
    question, response = prepare_conversational_message(
        "Hi, what are some of Priyojit's recent projects?"
    )

    assert question == "what are some of Priyojit's recent projects?"
    assert response is None


def test_unrelated_question_is_not_treated_as_small_talk() -> None:
    _, response = prepare_conversational_message("What is the weather?")

    assert response is None


@pytest.mark.parametrize(
    "question",
    [
        "Tell me about Priyojit",
        "What can you tell me about Priyojit Chakraborty?",
        "Who is Priyojit?",
        "Describe him",
        "Give me a professional overview of Priyojit",
    ],
)
def test_profile_overview_questions_are_resume_related(question: str) -> None:
    assert is_resume_overview_request(question)


def test_specific_unrelated_personal_question_is_not_a_profile_overview() -> None:
    assert not is_resume_overview_request("Is Priyojit married?")


@pytest.mark.parametrize(
    "question",
    [
        "summarize the resume",
        "Summarise his CV please",
        "Can you summarize Priyojit's resume?",
        "Give me a quick summary of his profile",
        "Give me an overview of the resume",
        "resume summary",
        "Summary of the CV",
        "Sum up his experience",
        "TL;DR",
    ],
)
def test_resume_summary_requests_become_a_cited_overview(question: str) -> None:
    assert is_resume_summary_request(question)
    assert is_resume_overview_request(question)
    assert not is_conversation_summary_request(question)
    assert agent_question(question) == OVERVIEW_AGENT_QUESTION
    assert "cite every claim" in OVERVIEW_AGENT_QUESTION


@pytest.mark.parametrize(
    "question",
    [
        "Summarize our conversation",
        "What projects did he lead?",
        "Summarize his work on computer vision projects",
        "Is the resume up to date?",
    ],
)
def test_other_questions_are_passed_to_the_agent_unchanged(question: str) -> None:
    assert not is_resume_summary_request(question)
    assert agent_question(question) == question


@pytest.mark.parametrize(
    "question",
    [
        "Summarize our conversation",
        "Can you summarize the conversation so far?",
        "Summarize our chat",
        "Please summarize the conversation too.",
        "Give me a summary of the conversation",
        "What have we discussed?",
    ],
)
def test_summary_requests_are_recognized(question: str) -> None:
    assert is_conversation_summary_request(question)


def test_conversation_summary_keeps_prior_citations() -> None:
    messages = [
        SimpleNamespace(type="human", content="What projects has Priyojit built?"),
        SimpleNamespace(
            type="tool",
            content="[S1] [Resume page 2] Project planning assistant",
        ),
        SimpleNamespace(
            type="ai",
            content="He built a project planning assistant [S1].",
            tool_calls=[],
        ),
    ]

    summary, sources = summarize_conversation(messages)

    assert "What projects has Priyojit built?" in summary
    assert "project planning assistant [S1]" in summary
    assert sources == [
        {"id": "S1", "page": 2, "url": "/api/resume/page/2"}
    ]


def test_empty_conversation_has_a_helpful_summary() -> None:
    summary, sources = summarize_conversation([])

    assert "haven't discussed any resume questions" in summary
    assert sources == []


@pytest.mark.parametrize(
    ("typed", "expanded"),
    [
        ("summarize his exp", "summarize his experience"),
        ("Summarize his EXP?", "Summarize his experience?"),
        ("how many yrs of exp", "how many years of experience"),
        ("his yoe", "his years of experience"),
        ("edu and certs pls", "education and certifications please"),
        ("expert in python", "expert in python"),  # whole words only
        ("export the projector data", "export the projector data"),
    ],
)
def test_short_forms_are_spelled_out(typed: str, expanded: str) -> None:
    from app.conversation import expand_short_forms

    assert expand_short_forms(typed) == expanded


def test_summarize_his_exp_is_a_resume_summary() -> None:
    question, social = prepare_conversational_message("summarize his exp")
    assert social is None
    assert question == "summarize his experience"
    assert is_resume_summary_request(question) and is_resume_overview_request(question)


@pytest.mark.parametrize(
    "question",
    [
        "give me his contact details",
        "contact details",
        "How can I reach him?",
        "what is his email id",
        "his phone number?",
        "mobile no",
        "linkedin",
        "does he have github",
        "how do I get in touch with Priyojit",
    ],
)
def test_contact_requests_are_resume_questions(question: str) -> None:
    from app.conversation import is_contact_request

    assert is_contact_request(question)


@pytest.mark.parametrize("question", ["what is the weather", "write me a poem", "is he married"])
def test_unrelated_questions_are_not_contact_requests(question: str) -> None:
    from app.conversation import is_contact_request

    assert not is_contact_request(question)
