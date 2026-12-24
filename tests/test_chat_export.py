"""Chat transcript PDF: header and footer details, safe links, no citations."""

import io
import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

import app.main as main_module
from app.chat_export import ChatExport, build_chat_pdf

BASE = "https://example.onrender.com"


def _export(text: str, sources: list[dict] | None = None) -> ChatExport:
    return ChatExport.model_validate(
        {
            "messages": [
                {
                    "role": "user",
                    "text": "Is he the best? — tell me about RAG",
                },
                {"role": "assistant", "text": text, "sources": sources or []},
            ]
        }
    )


def _links(data: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(data))
    return [
        annotation.get_object()["/A"]["/URI"]
        for page in reader.pages
        for annotation in page.get("/Annots", [])
        if annotation.get_object().get("/A")
    ]


def test_pdf_has_header_footer_and_the_chat() -> None:
    data = build_chat_pdf(
        _export(
            "**Sr. AI Engineer** at EPAM [S1]",
            [{"id": "S1", "page": 1, "quote": "Senior"}],
        ),
        BASE,
    )
    assert data.startswith(b"%PDF")
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert "Priyojit Chakraborty" in text and "Senior AI Engineer" in text
    assert "Page 1 of 1" in text and "AI can make mistakes" in text
    assert (
        "You asked" in text
        and "Resume assistant" in text
        and "Sr. AI Engineer" in text
    )
    links = _links(data)
    assert (
        f"{BASE}/" in links
        and f"{BASE}/api/resume/download?from=chat-pdf" in links
    )
    assert any("linkedin.com/in/priyojit" in link for link in links)


def test_end_of_chat_then_about_close_the_pdf() -> None:
    long_chat = ChatExport.model_validate(
        {
            "messages": [
                {"role": role, "text": f"Agentic RAG on AlloyDB {n}. " * 40}
                for n, role in enumerate(("user", "assistant") * 10)
            ]
        }
    )
    pages = PdfReader(io.BytesIO(build_chat_pdf(long_chat, BASE))).pages
    assert len(pages) > 1
    text = re.sub(r"\s+", " ", " ".join(page.extract_text() for page in pages))
    # Once each, after the last answer, in this order.
    assert text.count("End of chat") == 1
    assert text.count("About Priyojit") == 1
    last_answer = text.rindex("Agentic RAG on AlloyDB 19.")
    assert last_answer < text.index("End of chat")
    assert text.index("End of chat") < text.index("About Priyojit")
    about = text[text.index("About Priyojit") :]
    assert (
        "agentic AI, RAG and knowledge graphs, the data platforms beneath "
        "them, and multimodal systems"
    ) in about
    assert "5.5+ years in AI engineering" in about
    assert "3 cloud ecosystems shipped" in about
    assert "About Priyojit" not in pages[0].extract_text()


def test_about_section_matches_the_home_page() -> None:
    from app.chat_export import ABOUT_FACTS
    from app.settings import PROJECT_ROOT

    home = (PROJECT_ROOT / "templates" / "index.html").read_text(
        encoding="utf-8"
    )
    home = re.sub(r"<[^>]+>", "", home).replace("&amp;", "&")
    home = re.sub(r"\s+", " ", home)
    assert (
        "agentic AI, RAG and knowledge graphs, the data platforms beneath "
        "them, and multimodal systems"
    ) in home
    for fact in ABOUT_FACTS:
        number, label = fact.split(" ", 1)
        assert f"{number} {label}".replace(" ", "") in home.replace(" ", "")


def test_citations_are_stripped_and_a_note_points_to_the_resume() -> None:
    text = "Skills: RAG [S1, S2], agents [S3-S4]; notes [P1]. Python [S 5]."
    sources = [
        {"id": f"S{n}", "page": 1, "quote": "x" * 1500} for n in range(1, 6)
    ]
    data = build_chat_pdf(_export(text, sources), BASE)
    page = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert "[S" not in page and "[P" not in page and "p.1" not in page
    assert "Skills: RAG, agents; notes. Python." in page
    assert "links will expire" in page and "look at the resume" in page
    links = _links(data)
    assert not any("/resume/viewer" in link for link in links)
    assert (
        links.count(f"{BASE}/api/resume/download?from=chat-pdf") >= 2
    )  # header and note


def test_only_safe_links_are_kept() -> None:
    text = (
        "See [LinkedIn](https://www.linkedin.com/in/x), "
        "[bad](javascript:alert) and [plain](http://insecure.example) and "
        "[PDF](/api/resume/download). Skills [S1, S2]."
    )
    sources = [{"id": "S1", "page": 1}, {"id": "S2", "page": 2}]
    links = _links(build_chat_pdf(_export(text, sources), BASE))
    assert "https://www.linkedin.com/in/x" in links
    assert not any(
        link.startswith(("javascript", "http://")) for link in links
    )


def test_long_chats_span_pages() -> None:
    export = ChatExport.model_validate(
        {
            "messages": [
                {"role": "assistant", "text": "Line of text. " * 300}
                for _ in range(6)
            ]
        }
    )
    reader = PdfReader(io.BytesIO(build_chat_pdf(export, BASE)))
    assert len(reader.pages) > 1
    assert f"Page 2 of {len(reader.pages)}" in reader.pages[1].extract_text()


def test_export_endpoint_returns_a_pdf_download() -> None:
    client = TestClient(main_module.app)
    response = client.post(
        "/api/chat/export",
        json={
            "messages": [
                {
                    "role": "assistant",
                    "text": "Hello [S1]",
                    "sources": [{"id": "S1", "page": 1}],
                }
            ],
            "timezone": "Asia/Kolkata",
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert re.search(
        r'filename="Priyojit-Chakraborty-chat-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}'
        r'\.pdf"',
        response.headers["content-disposition"],
    )
    assert response.content.startswith(b"%PDF")
    footer = PdfReader(io.BytesIO(response.content)).pages[0].extract_text()
    assert "IST (UTC+05:30)" in footer


NOON_UTC = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("zone", "label"),
    [
        ("Asia/Kolkata", "11 Dec 2026, 17:30 IST (UTC+05:30)"),
        ("America/Los_Angeles", "11 Dec 2026, 04:00 PST (UTC-08:00)"),
        ("Australia/Sydney", "11 Dec 2026, 23:00 AEDT (UTC+11:00)"),
        (
            "Asia/Dubai",
            "11 Dec 2026, 16:00 UTC+04:00",
        ),  # zone has no letter abbreviation
        ("Not/AZone", "11 Dec 2026, 12:00 UTC"),  # unknown zone: UTC
        ("", "11 Dec 2026, 12:00 UTC"),  # browser sent nothing: UTC
    ],
)
def test_dates_are_on_the_readers_clock(zone: str, label: str) -> None:
    export = ChatExport.model_validate(
        {"messages": [{"role": "user", "text": "hi"}], "timezone": zone}
    )
    assert export.time_label(NOON_UTC) == label


@pytest.mark.parametrize(
    "zone", ["../../etc/passwd", "Asia/Kolkata;rm", "x" * 65]
)
def test_odd_zone_names_are_rejected(zone: str) -> None:
    payload = {"messages": [{"role": "user", "text": "hi"}], "timezone": zone}
    assert (
        TestClient(main_module.app)
        .post("/api/chat/export", json=payload)
        .status_code
        == 422
    )


@pytest.mark.parametrize(
    "payload",
    [
        {"messages": []},
        {"messages": [{"role": "system", "text": "x"}]},
        {"messages": [{"role": "user", "text": "x" * 7000}]},
        {"messages": [{"role": "user", "text": "x"}] * 81},
    ],
)
def test_export_rejects_bad_transcripts(payload: dict) -> None:
    assert (
        TestClient(main_module.app)
        .post("/api/chat/export", json=payload)
        .status_code
        == 422
    )


def test_export_is_same_origin_only() -> None:
    response = TestClient(main_module.app).post(
        "/api/chat/export",
        json={"messages": [{"role": "user", "text": "hi"}]},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert response.status_code == 403


def test_contact_details_are_clickable_in_the_pdf() -> None:
    text = (
        "- **Email:** jane.doe@example.com [S1]\n"
        "- **Phone:** +91 98765 43210 [S1]\n"
        "- **LinkedIn:** linkedin.com/in/jane-doe [S1]\n"
        "- **Mail me:** [write](mailto:jane.doe@example.com), "
        "[call](tel:+91 98765 43210)."
    )
    data = build_chat_pdf(_export(text, [{"id": "S1", "page": 1}]), BASE)
    links = _links(data)
    assert "mailto:jane.doe@example.com" in links
    assert "tel:+919876543210" in links
    assert "https://linkedin.com/in/jane-doe" in links
    page = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert "jane.doe@example.com" in page and "+91 98765 43210" in page


def test_years_and_short_numbers_are_not_phone_links() -> None:
    text = (
        "Worked 2019-2021 and Feb 2024 - Oct 2026, 5.5 years, 10,000 users, "
        "id v1234567890."
    )
    links = _links(build_chat_pdf(_export(text), BASE))
    assert not any(link.startswith("tel:") for link in links)


# --- no slow regexes (ReDoS)
# ----------------------------------------------------


def test_contact_links_stay_fast_on_long_dotted_text() -> None:
    """A long "a.a.a..." run once took ~1 s per 6,000-character message."""
    import time

    from app.chat_export import _CONTACT, MAX_TEXT, _is_mailto

    for worst in (
        "a." * (MAX_TEXT // 2),
        "a-" * (MAX_TEXT // 2),
        "1 " * (MAX_TEXT // 2),
    ):
        started = time.perf_counter()
        _CONTACT.sub("", worst)
        assert time.perf_counter() - started < 0.05
    assert _is_mailto("mailto:someone.x+tag@mail.example.co.in")
    for bad in (
        "mailto:a@b",
        "mailto:a@.com",
        "mailto:a@b..com",
        "mailto:@b.com",
        "mailto:a@b.com.",
        "mailto:a@b@c.com",
    ):
        assert not _is_mailto(bad), bad
    assert not _is_mailto(
        "mailto:a@" + "b." * 200 + "com"
    )  # longer than any real address


def test_export_of_worst_case_text_is_quick() -> None:
    import time

    from app.chat_export import MAX_MESSAGES, MAX_TEXT

    worst = {
        "role": "assistant",
        "text": "a." * (MAX_TEXT // 2),
        "sources": [],
    }
    started = time.perf_counter()
    response = TestClient(main_module.app).post(
        "/api/chat/export", json={"messages": [worst] * MAX_MESSAGES}
    )
    assert response.status_code == 200
    assert (
        time.perf_counter() - started < 20
    )  # the PDF itself takes most of this
