"""Resume downloads and profile link clicks (admin only, split into website and
chatbot), the public visitor counter, and the new skill notes in the assistant.
"""

import time
from datetime import date
from pathlib import Path
from typing import Self

import psycopg
import pytest
from fastapi.testclient import TestClient

import app.admin as admin_module
import app.link_clicks as links
import app.main as main_module
from app.access_control import Principal
from app.agent import load_resume_system_prompt
from app.faq import (
    CLICKHOUSE_FAQ,
    CLOUD_SERVICES_FAQ,
    CUSTOMER_FAQ,
    DATA_ENGINEERING_FAQ,
    DATABRICKS_FAQ,
    GRAPH_FAQ,
    MODEL_INTERNALS_FAQ,
    MODEL_SERVING_FAQ,
    PENTEST_AGENT_FAQ,
    PROFILE_NOTE_IDS,
    SAFETY_DATA_FAQ,
    SPEC_DRIVEN_FAQ,
    SYSTEM_DESIGN_FAQ,
    TEXT2QUERY_FAQ,
    find_faq,
)
from app.settings import Settings
from app.sql_guard import check_sql
from app.visitors import VisitorCounts

ROOT = Path(__file__).resolve().parents[1]
BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"
DAY = date(2026, 12, 12)
HOST = "priyojit-chakraborty-ai-engineer.onrender.com"


def _admin() -> Principal:
    return Principal(
        subject="admin",
        roles=frozenset({"admin"}),
        attributes={
            "clearance": "internal",
            "purpose": "resume_maintenance",
            "authenticated": "true",
            "login_at": str(time.time()),
        },
    )


# --- resume downloads
# --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tag", "referer", "expected"),
    [
        ("header", None, "Header button"),
        ("answer", f"https://{HOST}/", "Link in a chat answer"),
        ("chat-pdf", None, "Saved chat PDF"),
        (None, None, links.DIRECT),
        (None, f"https://{HOST}/privacy", links.SITE),
        (None, "https://www.linkedin.com/feed/", "linkedin.com"),
        (None, "https://lnkd.in/abc", "linkedin.com"),
        (None, "https://github.com/PriyojitComputerVision", "github.com"),
        (
            "<script>",
            "not a url",
            links.DIRECT,
        ),  # unknown tags are never stored
        (
            None,
            "https://Evil.Example:99999/",
            "evil.example",
        ),  # only a vetted host name is kept
    ],
)
def test_every_download_gets_a_safe_source_label(
    tag, referer, expected
) -> None:
    assert links.download_source(tag, referer, HOST) == expected


def test_bot_downloads_are_not_counted() -> None:
    assert (
        links.download_to_record("hero", None, HOST, "Googlebot/2.1") is None
    )
    assert (
        links.download_to_record("hero", None, HOST, BROWSER) == "Hero button"
    )


def test_download_endpoint_counts_after_the_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[tuple] = []
    monkeypatch.setattr(
        main_module, "record_download", lambda *args: recorded.append(args)
    )
    monkeypatch.setattr(
        main_module, "s3_delivery_available", lambda settings: True
    )
    monkeypatch.setattr(
        main_module,
        "create_resume_download_url",
        lambda settings: "https://example.test/resume",
    )
    monkeypatch.setattr(
        main_module, "_audit_request", lambda *args, **kwargs: None
    )
    with TestClient(main_module.app) as client:
        response = client.get(
            "/api/resume/download?from=hero",
            headers={"User-Agent": BROWSER},
            follow_redirects=False,
        )
        assert response.status_code == 307
        client.get(
            "/api/resume/download",
            headers={"User-Agent": "curl/8.4"},
            follow_redirects=False,
        )
    assert [args[1] for args in recorded] == ["Hero button"]


def test_the_sites_own_resume_links_carry_their_source() -> None:
    html = (ROOT / "templates/index.html").read_text(encoding="utf-8")
    for tag in ("header", "hero", "chat"):
        assert f'href="/api/resume/download?from={tag}"' in html
    assert (
        'href="/api/resume/download"' not in html
    )  # every page link is tagged
    assert "?from=viewer" in (ROOT / "templates/viewer.html").read_text(
        encoding="utf-8"
    )
    script = (ROOT / "static/app.js").read_text(encoding="utf-8")
    assert "`${internal}?from=answer`" in script


# --- profile link clicks
# -----------------------------------------------------------------


def test_clicks_count_once_per_link_place_and_day() -> None:
    session: dict = {}
    assert links.click_to_record(
        session, "linkedin", "header", BROWSER, DAY
    ) == ("linkedin", "Header")
    assert (
        links.click_to_record(session, "linkedin", "contact", BROWSER, DAY)
        is None
    )  # website again
    # The chatbot is counted apart from the website.
    assert links.click_to_record(
        session, "linkedin", "answer", BROWSER, DAY
    ) == ("linkedin", "Chat answer")
    assert (
        links.click_to_record(session, "linkedin", "chat", BROWSER, DAY)
        is None
    )
    assert links.click_to_record(
        session, "github", "footer", BROWSER, DAY
    ) == ("github", "Footer")
    assert (
        links.click_to_record(
            session, "linkedin", "header", BROWSER, date(2026, 12, 13)
        )
        is not None
    )
    assert (
        links.click_to_record({}, "twitter", "header", BROWSER, DAY) is None
    )  # unknown link
    assert links.click_to_record({}, "email", "nowhere", BROWSER, DAY) == (
        "email",
        "Elsewhere on the page",
    )
    assert (
        links.click_to_record({}, "phone", "contact", "Googlebot/2.1", DAY)
        is None
    )


def test_click_endpoint_is_same_origin_and_counts_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[tuple] = []
    monkeypatch.setattr(
        main_module, "record_link_event", lambda *args: recorded.append(args)
    )
    with TestClient(main_module.app) as client:
        headers = {"User-Agent": BROWSER, "Sec-Fetch-Site": "same-origin"}
        assert (
            client.post(
                "/api/clicks?target=github&place=contact", headers=headers
            ).status_code
            == 204
        )
        assert (
            client.post(
                "/api/clicks?target=github&place=header", headers=headers
            ).status_code
            == 204
        )
        assert (
            client.post(
                "/api/clicks?target=github&place=answer", headers=headers
            ).status_code
            == 204
        )
        cross = {"User-Agent": BROWSER, "Sec-Fetch-Site": "cross-site"}
        assert (
            client.post(
                "/api/clicks?target=linkedin", headers=cross
            ).status_code
            == 403
        )
    assert [args[1:3] for args in recorded] == [
        ("github", "Contact section"),
        ("github", "Chat answer"),
    ]


def test_link_sql_passes_the_guard() -> None:
    check_sql(
        "INSERT INTO link_clicks (click_day, target, source) VALUES (%s, "
        "%s, %s)",
        "request",
    )
    check_sql(
        "SELECT target, count(*), count(*) FILTER (WHERE click_day = %s) "
        "FROM link_clicks GROUP BY target",
        "request",
    )
    check_sql(
        "CREATE INDEX IF NOT EXISTS link_clicks_target_day_idx ON "
        "link_clicks (target, click_day)",
        "maintenance",
    )


class _Rows:
    def __init__(self, rows: list[tuple]) -> None:
        self.rows = rows

    def fetchall(self) -> list[tuple]:
        return self.rows


class _Connection:
    def __init__(self) -> None:
        self.calls = 0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: object = None) -> _Rows:
        self.calls += 1
        if self.calls == 1:
            return _Rows([("resume_pdf", 10, 2), ("linkedin", 5, 1)])
        return _Rows(
            [
                ("linkedin", "Header", 3, 1),
                ("linkedin", "Chat answer", 2, 0),
                ("resume_pdf", "Hero button", 6, 1),
                ("resume_pdf", "Link in a chat answer", 4, 1),
            ]
        )


def test_link_counts_split_website_and_chatbot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(links.psycopg, "connect", lambda url: _Connection())
    counts = links.link_counts("postgresql://example", DAY)
    assert (
        counts["linkedin"].total == 5
        and counts["linkedin"].chatbot == 2
        and counts["linkedin"].website == 3
    )
    assert (
        counts["resume_pdf"].chatbot == 4
        and counts["resume_pdf"].chatbot_today == 1
    )
    assert counts["resume_pdf"].website_today == 1
    assert counts["github"].total == 0  # never clicked yet


def test_recording_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(url: str) -> None:
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(links.psycopg, "connect", broken)
    links.record_download("postgresql://example", "Hero button", DAY)
    links.record_link_event("postgresql://example", "github", "Header", DAY)
    links.record_link_event(
        "", "github", "Header", DAY
    )  # no database configured


def test_admin_card_shows_downloads_and_clicks_by_website_and_chatbot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        admin_module,
        "visitor_counts",
        lambda url, day, fresh=False: VisitorCounts(9, 2),
    )
    counts = {
        target: links.LinkCounts(0, 0, []) for target in links.TARGET_LABELS
    }
    counts["resume_pdf"] = links.LinkCounts(
        10, 2, [("Hero button", 6), ("Link in a chat answer", 4)], 4, 1
    )
    counts["linkedin"] = links.LinkCounts(
        5, 1, [("Header", 3), ("Chat answer", 2)], 2, 0
    )
    monkeypatch.setattr(admin_module, "link_counts", lambda url, day: counts)
    payload = admin_module.stats_payload(Settings(), _admin())
    assert (
        payload["downloads"]["website"] == 6
        and payload["downloads"]["chatbot"] == 4
    )
    assert (
        payload["clicks"]["total"] == 5 and payload["clicks"]["chatbot"] == 2
    )
    linkedin = next(
        item
        for item in payload["clicks"]["links"]
        if item["target"] == "linkedin"
    )
    assert linkedin == {
        "target": "linkedin",
        "label": "LinkedIn",
        "total": 5,
        "today": 1,
        "website": 3,
        "chatbot": 2,
    }
    html = admin_module._stats_html(payload)
    assert "resume PDF downloads" in html and "Website 6 · Chatbot 4" in html
    assert (
        "clicks on profile and project links" in html
        and "<span>LinkedIn</span><b>Website 3 · Chatbot 2</b>" in html
    )
    assert "<span>Hero button</span><b>6</b>" in html


def test_admin_card_survives_a_database_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        admin_module,
        "visitor_counts",
        lambda url, day, fresh=False: VisitorCounts(9, 2),
    )

    def broken(url: str, day: date) -> None:
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(admin_module, "link_counts", broken)
    html = admin_module._stats_html(
        admin_module.stats_payload(Settings(), _admin())
    )
    assert (
        "Download count unavailable" in html
        and "Link clicks unavailable" in html
    )


def test_page_reports_profile_link_clicks_from_website_and_chatbot() -> None:
    script = (ROOT / "static/app.js").read_text(encoding="utf-8")
    assert 'new URL("/api/clicks", window.location.origin)' in script
    assert 'fetch(url, { method: "POST", keepalive: true' in script
    assert 'link.closest(".message-content") ? "answer" : "chat"' in script
    assert (
        '!link.closest(".footer-links")' in script
    )  # the License link is not a profile visit


# --- public visitor counter
# ----------------------------------------------------------------


def test_visitor_counter_band_and_footer_are_on_the_page() -> None:
    html = (ROOT / "templates/index.html").read_text(encoding="utf-8")
    assert (
        "data-visitor-band hidden" in html
        and 'data-agent-figure="counter"' in html
    )
    assert html.count("data-visitor-total") == 2  # band and footer
    assert "visitors since 12 Dec 2026" in html
    styles = (ROOT / "static/styles.css").read_text(encoding="utf-8")
    assert (
        ".footer-visitors { order: 3; flex: 1 1 100%;" in styles
    )  # its own row on phones
    script = (ROOT / "static/app.js").read_text(encoding="utf-8")
    assert "window.setTimeout(loadVisitorTally, 1500);" in script


# --- skill notes
# ----------------------------------------------------------------------------


NOTES = (
    MODEL_INTERNALS_FAQ,
    MODEL_SERVING_FAQ,
    CLOUD_SERVICES_FAQ,
    SYSTEM_DESIGN_FAQ,
    CUSTOMER_FAQ,
    SAFETY_DATA_FAQ,
)
# Added after the pentest-agent note (P13), so they are P14 to P19.
NEW_NOTES = (
    DATABRICKS_FAQ,
    GRAPH_FAQ,
    SPEC_DRIVEN_FAQ,
    DATA_ENGINEERING_FAQ,
    TEXT2QUERY_FAQ,
    CLICKHOUSE_FAQ,
)


@pytest.mark.parametrize(
    ("question", "note"),
    [
        ("Does he know vLLM?", MODEL_SERVING_FAQ),
        ("sglang experience", MODEL_SERVING_FAQ),
        ("Has he used LoRA and QLoRA?", MODEL_SERVING_FAQ),
        ("does he understand kv caching", MODEL_SERVING_FAQ),
        ("deploying on A100 GPUs in k8s", MODEL_SERVING_FAQ),
        ("mlops experience", MODEL_SERVING_FAQ),
        ("does he understand transformers", MODEL_INTERNALS_FAQ),
        ("what is his experience with quantization", MODEL_INTERNALS_FAQ),
        ("freezing layers", MODEL_INTERNALS_FAQ),
        ("lora bias none", MODEL_INTERNALS_FAQ),
        ("LoRA scaling factor", MODEL_INTERNALS_FAQ),
        ("does he know rankers", MODEL_INTERNALS_FAQ),
        ("Does he know SFT, PPO and RLHF?", MODEL_INTERNALS_FAQ),
        ("does he know kafka", CLOUD_SERVICES_FAQ),
        ("Azure Service Bus", CLOUD_SERVICES_FAQ),
        ("pub/sub", CLOUD_SERVICES_FAQ),
        ("does he know azure key vault", CLOUD_SERVICES_FAQ),
        ("AWS KMS and IAM", CLOUD_SERVICES_FAQ),
        ("CDN", CLOUD_SERVICES_FAQ),
        ("SQS", CLOUD_SERVICES_FAQ),
        ("kafka consumer groups and consumer lag", CLOUD_SERVICES_FAQ),
        ("does he know exactly once delivery", CLOUD_SERVICES_FAQ),
        ("dead letter topics", CLOUD_SERVICES_FAQ),
        ("is he good at system design", SYSTEM_DESIGN_FAQ),
        ("can he design scalable systems", SYSTEM_DESIGN_FAQ),
        ("customer satisfaction", CUSTOMER_FAQ),
        ("how does he work with clients", CUSTOMER_FAQ),
        ("stakeholder management", CUSTOMER_FAQ),
        ("has he used sandboxed code interpreters", SAFETY_DATA_FAQ),
        ("code execution sandbox", SAFETY_DATA_FAQ),
        ("malicious content detection", SAFETY_DATA_FAQ),
        ("does he know deduplication", SAFETY_DATA_FAQ),
        ("near duplicate detection", SAFETY_DATA_FAQ),
        # The home page group is "AI safety & data quality".
        ("Does he know AI safety?", SAFETY_DATA_FAQ),
        ("What does he know about AI safety?", SAFETY_DATA_FAQ),
        ("ai saftey", SAFETY_DATA_FAQ),
        ("data quality", SAFETY_DATA_FAQ),
        ("How does he ensure LLM safety?", SAFETY_DATA_FAQ),
        ("Does he know Databricks?", DATABRICKS_FAQ),
        ("models in unity catalog", DATABRICKS_FAQ),
        ("UC volumes", DATABRICKS_FAQ),
        ("Has he used ai_parse_document and ai_query?", DATABRICKS_FAQ),
        ("ai parser document", DATABRICKS_FAQ),
        ("databricks jobs and delta tables", DATABRICKS_FAQ),
        ("Does he know Databricks Vector Search?", DATABRICKS_FAQ),
        ("does he know lakebase", DATABRICKS_FAQ),
        ("durable agent server", DATABRICKS_FAQ),
        ("Does he know GraphDB?", GRAPH_FAQ),
        ("has he built knowledge graphs", GRAPH_FAQ),
        ("creating graphs based on ontology", GRAPH_FAQ),
        # Text2SQL and Text2Cypher: their own short note, not the graph one.
        ("Does he know Text2SQL?", TEXT2QUERY_FAQ),
        ("text to cypher", TEXT2QUERY_FAQ),
        ("Does he write Cypher queries?", TEXT2QUERY_FAQ),
        ("nl to sql", TEXT2QUERY_FAQ),
        ("spec driven development", SPEC_DRIVEN_FAQ),
        ("Does he use coding agents?", SPEC_DRIVEN_FAQ),
        ("data driven development", SPEC_DRIVEN_FAQ),
        ("does he know dbt", DATA_ENGINEERING_FAQ),
        (
            "Can agents create dbt models with a human in the loop?",
            DATA_ENGINEERING_FAQ,
        ),
        ("does he understand data contracts", DATA_ENGINEERING_FAQ),
        # ClickHouse: its own short note, not the data engineering one.
        ("clickhouse backpressure handling", CLICKHOUSE_FAQ),
        ("How does he handle backpressure in ClickHouse?", CLICKHOUSE_FAQ),
        ("ClickHouse ingestion from Kafka", CLICKHOUSE_FAQ),
        ("does he know clickhouse", CLICKHOUSE_FAQ),
        ("dbt with clickhouse", DATA_ENGINEERING_FAQ),
        # Without ClickHouse, backpressure is still system design.
        ("does he know backpressure", SYSTEM_DESIGN_FAQ),
        # The pentest note keeps its coding-agent question.
        (
            "Is he building a coding agent for penetration testing?",
            PENTEST_AGENT_FAQ,
        ),
    ],
)
def test_skill_questions_get_the_stored_note(question: str, note) -> None:
    assert find_faq(question) is note


@pytest.mark.parametrize(
    "question",
    [
        "Explain how transformers work in deep learning.",  # golden oos-03
        "What is Kafka?",
        "what is rlhf",
        "explain ppo",
        "how does self-attention work",
        "what is system design",
        "what is a code interpreter",
        "What is Lakebase?",
        "what is text2sql",
        "what is graphdb",
        "what is a knowledge graph",
        "what is dbt",
        "explain data contracts",
        "explain clickhouse",
        "What is AI safety?",
        "explain data quality",
    ],
)
def test_general_lessons_stay_out_of_scope(question: str) -> None:
    assert find_faq(question) is None


@pytest.mark.parametrize(
    "question",
    [
        "What RAG and GraphRAG technologies has he used?",
        "How does he secure and deploy AI agents?",
        "does he know kubernetes",
        "which clients has he worked for",
        # In the resume: the cited deployment answer.
        "does he use sandboxed agents",
        # In the resume: GraphRAG with Neo4j (golden skl-03).
        "Which graph database does he use for GraphRAG?",
        "does he know neo4j",
        "does he know graphrag",
        "What is the Agentic SDLC Accelerator?",
        "What data pipelines has he built?",
        "Does he know LangGraph?",
        # In the resume: guardrails and securing AI systems.
        "does he use guardrails",
        "how does he secure ai systems",
    ],
)
def test_resume_questions_are_not_taken_by_the_notes(question: str) -> None:
    assert find_faq(question) not in (*NOTES, *NEW_NOTES)


def test_notes_are_in_the_prompt_and_keep_earlier_ids() -> None:
    prompt = load_resume_system_prompt()
    ids = {
        item.question: note_id for note_id, item in PROFILE_NOTE_IDS.items()
    }
    assert [ids[note.question] for note in NOTES] == [
        "P7",
        "P8",
        "P9",
        "P10",
        "P11",
        "P12",
    ]
    assert [ids[note.question] for note in NEW_NOTES] == [
        "P14",
        "P15",
        "P16",
        "P17",
        "P18",
        "P19",
    ]
    for note in (*NOTES, *NEW_NOTES):
        assert not note.from_resume
        assert f"[{ids[note.question]}] Q: {note.question}" in prompt
    for term in (
        "vLLM",
        "SGLang",
        "QLoRA",
        "KV cach",
        "A100",
        "MLOps",
        "SFT",
        "PPO",
        "RLHF",
        "Kafka",
        "consumer groups",
        "exactly-once",
        "Key Vault",
        "KMS",
        "IAM",
        "CDN",
        "system design",
        "customer satisfaction",
        "sandboxed code interpreters",
        "malicious content detection",
        "duplicate detection",
        "Unity Catalog",
        "ai_parse_document",
        "ai_query",
        "Lakebase",
        "Durable agent server",
        "GraphDB",
        "Ontology-based graph creation",
        "Text2SQL",
        "Text2Cypher",
        "Spec-driven development",
        "dbt models",
        "Data contracts",
        "ClickHouse",
    ):
        assert term in prompt, term
    # Text2Cypher, not a claim of hand-written Cypher.
    assert "rather than hand-writing Cypher" in TEXT2QUERY_FAQ.answer
    # The graph note points to it instead of repeating it.
    assert "Text2SQL and Text2Cypher answer" in GRAPH_FAQ.answer
    assert "GraphCypherQAChain" not in GRAPH_FAQ.answer
    # ClickHouse: its own answer, which reads right for "how does he...".
    assert not CLICKHOUSE_FAQ.answer.startswith("Yes")
    assert "too many parts" in CLICKHOUSE_FAQ.answer
    assert "ClickHouse backpressure answer" in DATA_ENGINEERING_FAQ.answer
    assert "too many parts" not in DATA_ENGINEERING_FAQ.answer
    assert (
        "**none**" in MODEL_INTERNALS_FAQ.answer
        and "lora_only" in MODEL_INTERNALS_FAQ.answer
    )


def test_skills_are_shown_on_the_page() -> None:
    html = (ROOT / "templates/index.html").read_text(encoding="utf-8")
    for group in (
        "Model internals &amp; training",
        "Model serving &amp; MLOps",
        "Cloud messaging &amp; security",
        "System design &amp; customers",
        "AI safety &amp; data quality",
        "Knowledge graphs &amp; Text2Query",
        "Databricks &amp; lakehouse AI",
        "Data engineering &amp; dbt",
        "Spec-driven development",
    ):
        assert f"<h3>{group}</h3>" in html
    for chip in (
        "vLLM",
        "SGLang",
        "QLoRA",
        "KV caching",
        "A100",
        "SFT",
        "PPO",
        "RLHF",
        "Kafka",
        "Azure Service Bus",
        "Pub/Sub",
        "Key Vault",
        "KMS",
        "IAM",
        "CDN",
        "Customer satisfaction",
        "GraphDB",
        "Text2Cypher",
        "Text2SQL",
        "Ontology-based graph creation",
        "Unity Catalog",
        "ai_parse_document",
        "ai_query",
        "Lakebase",
        "Durable agent server",
        "dbt models",
        "Data contracts",
        "ClickHouse",
        "Coding agents",
    ):
        assert f"<span>{chip}</span>" in html, chip


def test_golden_dataset_covers_the_notes() -> None:
    from scripts.evaluate_golden import (
        classify_behavior,
        load_dataset,
        score_item,
    )

    items = [
        item for item in load_dataset() if item.expected_behavior == "note"
    ]
    # 16 (one more each on Kafka and AI safety), 5 on pentest-agent, and 17
    # on Databricks, graphs, Text2SQL, spec-driven development, data
    # engineering and ClickHouse.
    assert len(items) == 38
    for item in items:
        note = find_faq(item.question)
        assert note in (*NOTES, PENTEST_AGENT_FAQ, *NEW_NOTES), item.id
        assert score_item(
            item,
            note.answer,
            [],
            classify_behavior(note.answer, [], False, True),
        )["passed"], item.id
