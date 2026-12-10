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
    assert sources == [{"id": "S1", "page": 1, "url": "/api/resume/page/1"}]


def test_missing_or_fabricated_citations_trigger_safe_fallback() -> None:
    assert enforce_resume_citations(
        "Unsupported claim [S2].", ["[S1] [Resume page 1]"]
    )[0] == (UNSUPPORTED_ANSWER)
    assert enforce_resume_citations("Unsupported claim.", ["[S1] [Resume page 1]"])[
        0
    ] == (UNSUPPORTED_ANSWER)
