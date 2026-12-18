from app.guardrails import (
    UNSUPPORTED_ANSWER,
    enforce_resume_citations,
    redact_sensitive_text,
)


def test_card_numbers_are_redacted_but_emails_and_phone_numbers_are_kept() -> (
    None
):
    text = (
        "Email alex@example.com, card 4111 1111 1111 1111, phone +91 "
        "9674247828"
    )

    redacted = redact_sensitive_text(text)

    assert "4111 1111 1111 1111" not in redacted
    assert "[REDACTED CREDIT CARD]" in redacted
    assert "alex@example.com" in redacted
    assert "+91 9674247828" in redacted
    assert (
        "REDACTED EMAIL" not in redacted and "REDACTED PHONE" not in redacted
    )


def test_long_phone_numbers_are_not_mistaken_for_cards() -> None:
    # 13-15 digits with a country code, or failing the Luhn check, are kept.
    for phone in (
        "+91 033 2456 7890",
        "+1-212-555-0199-12",
        "0091 98765 43210 9",
    ):
        assert redact_sensitive_text(f"Call {phone}") == f"Call {phone}"


def test_contact_details_in_answers_and_quotes_are_kept() -> None:
    answer, sources = enforce_resume_citations(
        "Reach him at alex@example.com or +91 9674247828 [S1].",
        [
            (
                "[S1] [Resume page 1]\n<resume_passage>\nalex@example.com | "
                "+91 9674247828\n</resume_passage>"
            )
        ],
    )

    assert "alex@example.com" in answer and "+91 9674247828" in answer
    assert sources[0]["quote"] == "alex@example.com | +91 9674247828"


def test_citations_must_map_to_retrieved_source_ids() -> None:
    answer, sources = enforce_resume_citations(
        "Priyojit has 5.5 years of experience [S1].",
        ["[S1] [Resume page 1] Professional overview"],
    )

    assert answer.endswith("[S1].")
    assert sources == [
        {"id": "S1", "page": 1, "url": "/api/resume/page/1", "quote": ""}
    ]


def test_missing_or_fabricated_citations_trigger_safe_fallback() -> None:
    assert enforce_resume_citations(
        "Unsupported claim [S2].", ["[S1] [Resume page 1]"]
    )[0] == (UNSUPPORTED_ANSWER)
    assert enforce_resume_citations(
        "Unsupported claim.", ["[S1] [Resume page 1]"]
    )[0] == (UNSUPPORTED_ANSWER)


def test_profile_note_markers_are_accepted_and_labelled() -> None:
    from app.guardrails import PROFILE_NOTE_FOOTER, enforce_resume_citations

    answer, sources = enforce_resume_citations(
        "His notice period is 60 days and negotiable [P3].",
        [],
        {"P1", "P2", "P3"},
    )

    assert (
        answer == "His notice period is 60 days and "
        f"negotiable.\n\n{PROFILE_NOTE_FOOTER}"
    )
    assert sources == []


def test_mixed_resume_and_profile_citations() -> None:
    from app.guardrails import enforce_resume_citations

    answer, sources = enforce_resume_citations(
        "He is a Senior AI Engineer [S1]. He has led teams of 7 or more [P1].",
        ["[S1] [Resume page 1] Senior AI Engineer"],
        {"P1"},
    )

    assert "[S1]" in answer and "[P1]" not in answer
    assert sources == [
        {"id": "S1", "page": 1, "url": "/api/resume/page/1", "quote": ""}
    ]


def test_unknown_profile_note_marker_is_rejected() -> None:
    from app.guardrails import UNSUPPORTED_ANSWER, enforce_resume_citations

    assert enforce_resume_citations("Made up [P9].", [], {"P1"}) == (
        UNSUPPORTED_ANSWER,
        [],
    )
    assert enforce_resume_citations("Made up [P1].", []) == (
        UNSUPPORTED_ANSWER,
        [],
    )


def test_citations_carry_the_passage_text_for_the_viewer() -> None:
    from app.guardrails import enforce_resume_citations

    tool_result = (
        "[S1] [Resume page 2]\n<resume_passage>\nM.Tech  Embedded Systems\n"
        "Vellore Institute of Technology\n</resume_passage>"
    )
    _answer, sources = enforce_resume_citations(
        "He studied at VIT [S1].", [tool_result]
    )

    assert (
        sources[0]["quote"]
        == "M.Tech Embedded Systems Vellore Institute of Technology"
    )


CANONICAL = "https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/"


def test_every_linkedin_address_becomes_the_real_profile() -> None:
    from app.guardrails import canonical_linkedin

    for written in (
        "linkedin.com/priyojit",
        "www.linkedin.com/in/priyojit",
        "https://linkedin.com/in/someone-else/",
        "https://in.linkedin.com/in/priyojit-chakraborty",
        CANONICAL,
    ):
        assert (
            canonical_linkedin(f"LinkedIn: {written}.")
            == f"LinkedIn: {CANONICAL}."
        )
    markdown = canonical_linkedin(
        "[linkedin.com/priyojit](https://linkedin.com/priyojit)"
    )
    assert markdown == f"[{CANONICAL}]({CANONICAL})"
    assert (
        canonical_linkedin("He uses LinkedIn Learning.")
        == "He uses LinkedIn Learning."
    )


def test_answers_get_the_real_linkedin_but_quotes_keep_the_resume_text() -> (
    None
):
    answer, sources = enforce_resume_citations(
        "LinkedIn: linkedin.com/priyojit [S1].",
        [
            (
                "[S1] [Resume page 1]\n<resume_passage>"
                "\nlinkedin.com/priyojit\n</resume_passage>"
            )
        ],
    )
    assert CANONICAL in answer and "linkedin.com/priyojit " not in answer
    assert (
        sources[0]["quote"] == "linkedin.com/priyojit"
    )  # still matches the PDF for highlighting
