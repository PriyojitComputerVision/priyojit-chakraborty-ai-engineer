from app.guardrails import (
    UNSUPPORTED_ANSWER,
    enforce_resume_citations,
    redact_sensitive_text,
)


def test_sensitive_input_is_redacted_before_embedding_or_agent_memory() -> None:
    text = "Email alex@example.com, card 4111 1111 1111 1111, phone +91 9674247828"

    redacted = redact_sensitive_text(text)

    assert "alex@example.com" not in redacted
    assert "4111 1111 1111 1111" not in redacted
    assert "9674247828" not in redacted
    assert "[REDACTED EMAIL]" in redacted
    assert "[REDACTED CREDIT CARD]" in redacted
    assert "[REDACTED PHONE]" in redacted


def test_citations_must_map_to_retrieved_source_ids() -> None:
    answer, sources = enforce_resume_citations(
        "Priyojit has 5.5 years of experience [S1].",
        ["[S1] [Resume page 1] Professional overview"],
    )

    assert answer.endswith("[S1].")
    assert sources == [{"id": "S1", "page": 1, "url": "/api/resume/page/1", "quote": ""}]


def test_missing_or_fabricated_citations_trigger_safe_fallback() -> None:
    assert enforce_resume_citations(
        "Unsupported claim [S2].", ["[S1] [Resume page 1]"]
    )[0] == (UNSUPPORTED_ANSWER)
    assert enforce_resume_citations("Unsupported claim.", ["[S1] [Resume page 1]"])[
        0
    ] == (UNSUPPORTED_ANSWER)


def test_profile_note_markers_are_accepted_and_labelled() -> None:
    from app.guardrails import PROFILE_NOTE_FOOTER, enforce_resume_citations

    answer, sources = enforce_resume_citations(
        "His notice period is 60 days and negotiable [P3].", [], {"P1", "P2", "P3"}
    )

    assert answer == f"His notice period is 60 days and negotiable.\n\n{PROFILE_NOTE_FOOTER}"
    assert sources == []


def test_mixed_resume_and_profile_citations() -> None:
    from app.guardrails import enforce_resume_citations

    answer, sources = enforce_resume_citations(
        "He is a Senior AI Engineer [S1]. He has led teams of 7 or more [P1].",
        ["[S1] [Resume page 1] Senior AI Engineer"],
        {"P1"},
    )

    assert "[S1]" in answer and "[P1]" not in answer
    assert sources == [{"id": "S1", "page": 1, "url": "/api/resume/page/1", "quote": ""}]


def test_unknown_profile_note_marker_is_rejected() -> None:
    from app.guardrails import UNSUPPORTED_ANSWER, enforce_resume_citations

    assert enforce_resume_citations("Made up [P9].", [], {"P1"}) == (UNSUPPORTED_ANSWER, [])
    assert enforce_resume_citations("Made up [P1].", []) == (UNSUPPORTED_ANSWER, [])


def test_citations_carry_the_passage_text_for_the_viewer() -> None:
    from app.guardrails import enforce_resume_citations

    tool_result = (
        "[S1] [Resume page 2]\n<resume_passage>\nM.Tech  Embedded Systems\n"
        "Vellore Institute of Technology\n</resume_passage>"
    )
    _answer, sources = enforce_resume_citations("He studied at VIT [S1].", [tool_result])

    assert sources[0]["quote"] == "M.Tech Embedded Systems Vellore Institute of Technology"
