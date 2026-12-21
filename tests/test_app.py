from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import CitationSource, app
from app.settings import Settings


@pytest.fixture
def client():
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def mock_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        main_module, "record_audit_event", lambda *_args, **_kwargs: None
    )


def test_homepage_and_resume_download_redirect_to_s3(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main_module,
        "create_resume_download_url",
        lambda _settings: "https://example.test/presigned-resume",
    )
    homepage = client.get("/")
    resume = client.get("/api/resume/download")

    assert homepage.status_code == 200
    assert "Priyojit Chakraborty" in homepage.text
    assert "Sr AI Engineer at EPAM Systems" in homepage.text
    assert "5.5 years of experience" in homepage.text
    assert "Personal overview" in homepage.text
    assert "AWS Strands Agents" in homepage.text
    assert "Technical skills" in homepage.text
    assert "Domains worked on" in homepage.text
    assert "Construction &amp; infrastructure" in homepage.text
    assert homepage.text.count("data-mobile-disclosure") == 2
    assert (
        '<strong class="timeline-company">EPAM Systems</strong>'
        in homepage.text
    )
    assert (
        '<strong class="timeline-company">Accenture</strong>' in homepage.text
    )
    assert (
        '<strong class="timeline-company">Tata Consultancy Services</strong>'
        in homepage.text
    )
    assert resume.status_code == 307
    assert (
        resume.headers["location"] == "https://example.test/presigned-resume"
    )
    assert homepage.headers["cross-origin-embedder-policy"] == "require-corp"
    assert homepage.headers["cross-origin-resource-policy"] == "same-origin"
    assert homepage.headers["cross-origin-opener-policy"] == "same-origin"


def test_citation_redirect_is_fixed_to_resume_object_and_page(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main_module,
        "create_resume_page_url",
        lambda _settings, _page: "https://example.test/signed-pdf",
    )

    response = client.get("/api/resume/page/2?key=another-object")

    assert response.status_code == 307
    assert (
        response.headers["location"]
        == "https://example.test/signed-pdf#page=2"
    )


def test_citation_page_outside_resume_returns_404(client: TestClient) -> None:
    response = client.get("/api/resume/page/99")

    assert response.status_code == 404


def test_small_talk_is_answered_without_model_credentials(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/chat",
        json={"question": "Hey"},
    )

    assert response.status_code == 200
    assert response.json()["cached"] is True
    assert response.json()["cache_type"] == "social"
    assert response.json()["calls_remaining"] == 9
    assert response.json()["sources"] == []
    assert "Hey!" in response.json()["answer"]


@pytest.mark.parametrize(
    ("question", "resume_related"),
    [
        ("Which projects has Priyojit led recently?", True),
        (
            "Which agent frameworks and cloud platforms does he work with?",
            True,
        ),
        ("Hi, which projects has Priyojit led recently?", True),
        ("Tell me about Priyojit Chakraborty", False),
    ],
)
def test_resume_questions_use_vector_retrieval(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    resume_related: bool,
) -> None:
    settings = Settings(
        openrouter_api_key_1="test-key-1",
        openrouter_api_key_2="test-key-2",
    )
    monkeypatch.setitem(
        app.dependency_overrides, main_module.get_settings, lambda: settings
    )
    embedded_questions: list[str] = []
    searched_questions: list[str] = []

    class FakeEmbeddings:
        def embed_query(self, query: str) -> list[float]:
            embedded_questions.append(query)
            return [1.0] * 2048

    embeddings = FakeEmbeddings()
    monkeypatch.setattr(
        main_module, "OpenRouterEmbeddings", lambda **_kwargs: embeddings
    )

    class FakeRetriever:
        def __init__(self, *_args: object) -> None:
            pass

        def search(
            self, query: str, query_vector: list[float]
        ) -> list[dict[str, object]]:
            searched_questions.append(query)
            return [
                {"content": "Relevant resume passage", "metadata": {"page": 1}}
            ]

        def is_resume_related(self, _results: object) -> bool:
            return resume_related

    class FakeCache:
        def __init__(self, *_args: object) -> None:
            pass

        def lookup(self, _vector: list[float]) -> None:
            return None

        def store(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(main_module, "HybridRetriever", FakeRetriever)
    monkeypatch.setattr(main_module, "SemanticAnswerCache", FakeCache)
    monkeypatch.setattr(
        main_module, "model_budget_available", lambda *_args: True
    )
    monkeypatch.setattr(
        main_module, "_get_resume_agent", lambda *_args: object()
    )
    monkeypatch.setattr(
        main_module,
        "_agent_answer",
        lambda *_args, **_kwargs: (
            "Grounded resume answer [S1]",
            [{"id": "S1", "page": 1, "url": "/api/resume/page/1"}],
        ),
    )

    response = client.post("/api/chat", json={"question": question})
    expected_query = question.removeprefix("Hi, ").strip()

    assert response.status_code == 200
    assert embedded_questions == [expected_query]
    assert searched_questions == [expected_query]
    assert response.json()["answer"] == "Grounded resume answer [S1]"
    assert response.json()["sources"][0]["id"] == "S1"


def test_chat_summarizes_prior_conversation_without_vector_search(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        openrouter_api_key_1="",
        openrouter_api_key_2="",
    )
    monkeypatch.setitem(
        app.dependency_overrides, main_module.get_settings, lambda: settings
    )
    state = SimpleNamespace(
        values={
            "messages": [
                SimpleNamespace(
                    type="human", content="What projects has he built?"
                ),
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
        }
    )

    class FakeAgent:
        def get_state(self, config: dict[str, object]) -> SimpleNamespace:
            assert config["configurable"]["thread_id"]
            return state

    monkeypatch.setattr(main_module, "_resume_agent", FakeAgent())
    monkeypatch.setattr(
        main_module,
        "OpenRouterEmbeddings",
        lambda **_kwargs: pytest.fail(
            "A summary should not query embeddings."
        ),
    )

    response = client.post(
        "/api/chat",
        json={"question": "Summarize our conversation"},
    )

    assert response.status_code == 200
    assert response.json()["cache_type"] == "summary"
    assert "project planning assistant [S1]" in response.json()["answer"]
    assert response.json()["sources"] == [
        {"id": "S1", "page": 2, "url": "/api/resume/page/2", "quote": ""}
    ]


def test_websocket_summarizes_prior_conversation(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        openrouter_api_key_1="",
        openrouter_api_key_2="",
    )
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    state = SimpleNamespace(
        values={
            "messages": [
                SimpleNamespace(
                    type="human", content="What skills does he use?"
                ),
                SimpleNamespace(
                    type="tool", content="[S1] [Resume page 1] LangChain"
                ),
                SimpleNamespace(
                    type="ai",
                    content="He uses LangChain [S1].",
                    tool_calls=[],
                ),
            ]
        }
    )

    class FakeAgent:
        async def aget_state(
            self, config: dict[str, object]
        ) -> SimpleNamespace:
            assert config["configurable"]["thread_id"]
            return state

    monkeypatch.setattr(main_module, "_resume_agent", FakeAgent())
    monkeypatch.setattr(
        main_module,
        "OpenRouterEmbeddings",
        lambda **_kwargs: pytest.fail(
            "A summary should not query embeddings."
        ),
    )
    client.get("/api/session")

    with client.websocket_connect(
        "/api/chat/stream",
        headers={"origin": "http://testserver"},
    ) as websocket:
        websocket.send_json({"question": "Can you recap our conversation?"})
        tokens = []
        response = websocket.receive_json()
        while response["type"] in {"step", "token"}:
            if response["type"] == "token":
                tokens.append(response["text"])
            response = websocket.receive_json()
        assert (
            "".join(tokens).strip() == response["answer"].strip()
        )  # streamed first

    assert response["type"] == "complete"
    assert response["cache_type"] == "summary"
    assert "He uses LangChain [S1]." in response["answer"]
    assert response["sources"][0]["page"] == 1


def test_faq_endpoint_includes_questions_from_the_profile(
    client: TestClient,
) -> None:
    response = client.get("/api/faqs")

    assert response.status_code == 200
    questions = [item["question"] for item in response.json()["items"]]
    assert "What RAG and GraphRAG technologies has he used?" in questions
    assert "How does he secure and deploy AI agents?" in questions


def test_resume_chat_reports_missing_model_configuration(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        app.dependency_overrides,
        main_module.get_settings,
        lambda: Settings(
            openrouter_api_key_1="",
            openrouter_api_key_2="",
        ),
    )
    response = client.post(
        "/api/chat",
        json={"question": "Which projects has Priyojit led recently?"},
    )

    assert response.status_code == 503
    assert "OPENROUTER_API_KEY_1" in response.json()["detail"]


def test_ingestion_is_not_exposed_as_an_api(client: TestClient) -> None:
    response = client.post("/api/admin/ingest")

    assert response.status_code == 404


def test_chat_rejects_empty_question(client: TestClient) -> None:
    response = client.post("/api/chat", json={"question": "   "})

    assert response.status_code == 422


def test_chat_rejects_client_supplied_session_or_resume_ids(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/chat",
        json={
            "question": "How much experience do you have?",
            "thread_id": "someone-else",
        },
    )

    assert response.status_code == 422


def test_model_details_are_not_exposed(client: TestClient) -> None:
    # Which models and provider power the assistant is not published: no
    # endpoint, nothing in the page.
    settings = main_module.get_settings()

    assert client.get("/api/models").status_code == 404
    homepage = client.get("/").text
    script = client.get("/static/app.js").text
    for detail in (
        settings.openrouter_model,
        settings.embedding_model,
        "/api/models",
    ):
        assert detail not in homepage
        assert detail not in script
    assert "chat-models" not in homepage


def test_citation_source_validation_rejects_non_local_resume_urls() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CitationSource(
            id="S1", page=1, url="https://attacker.example/file.pdf"
        )


def test_websocket_rejects_cross_origin_connections(
    client: TestClient,
) -> None:
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "/api/chat/stream",
            headers={"origin": "https://attacker.example"},
        ),
    ):
        pass


def test_websocket_responds_to_greeting_and_updates_session_quota(
    client: TestClient,
) -> None:
    client.get("/api/session")
    with client.websocket_connect(
        "/api/chat/stream",
        headers={"origin": "http://testserver"},
    ) as websocket:
        websocket.send_json({"question": "Hey"})
        tokens = []
        response = websocket.receive_json()
        while response["type"] in {"step", "token"}:
            if response["type"] == "token":
                tokens.append(response["text"])
            response = websocket.receive_json()
        assert (
            "".join(tokens).strip() == response["answer"].strip()
        )  # streamed first

    assert response["type"] == "complete"
    assert response["cached"] is True
    assert response["cache_type"] == "social"
    assert response["calls_remaining"] == 9
    assert response["sources"] == []
    assert "Hey!" in response["answer"]
    assert client.get("/api/session").json()["remaining"] == 9


@pytest.mark.parametrize(
    ("question", "resume_related"),
    [
        ("Which projects has Priyojit led recently?", True),
        ("Tell me about Priyojit Chakraborty", False),
    ],
)
def test_websocket_streams_agent_tokens_and_validated_citations(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    resume_related: bool,
) -> None:
    settings = Settings(
        openrouter_api_key_1="test-key-1",
        openrouter_api_key_2="test-key-2",
    )
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(
        main_module, "_audit_request", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        main_module, "model_budget_available", lambda *_args: True
    )

    class FakeEmbeddings:
        def embed_query(self, _query: str) -> list[float]:
            return [1.0] * 2048

    monkeypatch.setattr(
        main_module, "OpenRouterEmbeddings", lambda **_kwargs: FakeEmbeddings()
    )

    searched_questions: list[str] = []

    class FakeRetriever:
        def __init__(self, *_args: object) -> None:
            pass

        def search(
            self, query: str, **_kwargs: object
        ) -> list[dict[str, object]]:
            searched_questions.append(query)
            return [{"content": "Python experience", "metadata": {"page": 1}}]

        def is_resume_related(self, _results: object) -> bool:
            return resume_related

    class FakeCache:
        def __init__(self, *_args: object) -> None:
            pass

        def lookup(self, _vector: list[float]) -> None:
            return None

        def store(self, *_args: object) -> None:
            return None

    class FakeAgent:
        async def astream(self, *_args: object, **_kwargs: object):
            yield (
                "updates",
                {
                    "model": {
                        "messages": [
                            SimpleNamespace(
                                type="ai",
                                content="",
                                tool_calls=[{"args": {"query": "skills"}}],
                            )
                        ]
                    }
                },
            )
            yield (
                "messages",
                (
                    SimpleNamespace(
                        type="AIMessageChunk", content="Python [S1]"
                    ),
                    {},
                ),
            )

        async def aget_state(self, _config: object) -> SimpleNamespace:
            return SimpleNamespace(
                values={
                    "messages": [
                        SimpleNamespace(
                            type="human",
                            content=question,
                        ),
                        SimpleNamespace(
                            type="tool",
                            content="[S1] [Resume page 1] Python experience",
                        ),
                        SimpleNamespace(
                            type="ai",
                            content="## Skills\n- Python development [S1].",
                        ),
                    ]
                }
            )

    monkeypatch.setattr(main_module, "HybridRetriever", FakeRetriever)
    monkeypatch.setattr(main_module, "SemanticAnswerCache", FakeCache)
    monkeypatch.setattr(
        main_module, "_get_resume_agent", lambda *_args: FakeAgent()
    )
    client.get("/api/session")

    with client.websocket_connect(
        "/api/chat/stream",
        headers={"origin": "http://testserver"},
    ) as websocket:
        websocket.send_json({"question": question})
        events = []
        while not events or events[-1]["type"] not in {"complete", "error"}:
            events.append(websocket.receive_json())

    assert events[0]["type"] == "queued"
    assert {"type": "token", "text": "Python [S1]"} in events
    stages = [event["stage"] for event in events if event["type"] == "step"]
    assert stages[:2] == ["guardrails", "scope"]
    assert "cache" not in stages  # a cache miss is not shown to visitors
    assert "search" in stages and "verify" in stages
    complete = events[-1]
    assert [step["stage"] for step in complete["steps"]] == stages
    assert complete["type"] == "complete"
    assert complete["answer"] == "## Skills\n- Python development [S1]."
    assert complete["sources"] == [
        {"id": "S1", "page": 1, "url": "/api/resume/page/1", "quote": ""}
    ]
    assert searched_questions == [question]


def test_session_quota_is_ten_questions_and_is_displayed(
    client: TestClient,
) -> None:
    for remaining in range(9, -1, -1):
        response = client.post(
            "/api/chat",
            json={"question": "Hey"},
        )
        assert response.status_code == 200
        assert response.json()["calls_remaining"] == remaining

    status_response = client.get("/api/session")
    over_quota = client.post(
        "/api/chat",
        json={"question": "Hey"},
    )

    body = status_response.json()
    assert {k: body[k] for k in ("limit", "used", "remaining")} == {
        "limit": 10,
        "used": 10,
        "remaining": 0,
    }
    assert body["chatbot_available"] is True
    # The day's call count is admin-only: never in the public session status.
    assert not {
        "daily_limit",
        "daily_used",
        "daily_remaining",
        "daily_keys",
    } & set(body)
    assert over_quota.status_code == 429


def test_security_metadata_routes_and_api_docs(client: TestClient) -> None:
    robots = client.get("/robots.txt")
    sitemap = client.get("/sitemap.xml")
    security = client.get("/.well-known/security.txt")

    assert robots.status_code == 200
    assert "Disallow: /\n" in robots.text and "/api/" not in robots.text
    assert "Sitemap:" in robots.text
    assert sitemap.status_code == 200
    assert "<loc>http://testserver/</loc>" in sitemap.text
    assert "Contact: mailto:" in security.text
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_unlisted_origin_is_not_allowed_by_cors(client: TestClient) -> None:
    response = client.get("/", headers={"Origin": "https://untrusted.example"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def _fail_if_model_used(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError(
            "FAQ answers must not reach the model or the daily quota"
        )

    monkeypatch.setattr(main_module, "_get_resume_agent", boom)
    monkeypatch.setattr(main_module, "model_budget_available", boom)
    monkeypatch.setattr(main_module, "OpenRouterEmbeddings", boom)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What are some of Priyojit's recent projects?", "P6"),
        ("Summarize the resume", "Senior AI Engineer"),
        ("summarise his resume!", "EPAM"),
    ],
)
def test_suggested_questions_use_stored_answers_without_the_model(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    expected: str,
) -> None:
    _fail_if_model_used(monkeypatch)
    monkeypatch.setattr(
        main_module, "_audit_request", lambda *_args, **_kwargs: None
    )

    response = client.post("/api/chat", json={"question": question})

    assert response.status_code == 200
    body = response.json()
    assert body["cache_type"] == "faq"
    assert body["cached"] is True
    assert expected in body["answer"]
    assert "[S1]" in body["answer"]
    assert body["sources"]
    assert all(
        source["url"] == f"/api/resume/page/{source['page']}"
        for source in body["sources"]
    )
    assert body["calls_remaining"] == 10
    assert client.get("/api/session").json()["remaining"] == 10
    assert [step["stage"] for step in body["steps"]] == ["cache"]
    assert "No cached answer" not in str(body["steps"])


def test_websocket_answers_suggested_questions_from_stored_answers(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fail_if_model_used(monkeypatch)
    monkeypatch.setattr(
        main_module, "_audit_request", lambda *_args, **_kwargs: None
    )
    client.get("/api/session")

    with client.websocket_connect(
        "/api/chat/stream",
        headers={"origin": "http://testserver"},
    ) as websocket:
        websocket.send_json(
            {"question": "Can you summarize Priyojit's resume?"}
        )
        events = []
        while not events or events[-1]["type"] not in {"complete", "error"}:
            events.append(websocket.receive_json())

    complete = events[-1]
    assert complete["type"] == "complete"
    assert complete["cache_type"] == "faq"
    assert "Senior AI Engineer" in complete["answer"]
    assert complete["sources"]
    assert client.get("/api/session").json()["remaining"] == 10


def test_homepage_shows_admin_login_links(client: TestClient) -> None:
    homepage = client.get("/").text

    assert 'aria-label="Admin login"' in homepage
    assert (
        '<a href="/admin" rel="nofollow" data-admin-login '
        'aria-haspopup="dialog">Admin login</a>' in homepage
    )
    assert 'id="admin-login-dialog"' in homepage


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What is his notice period?", "60 days"),
        (
            "Is he a fit for a Forward Deployed Engineer role?",
            "Forward Deployed Engineer",
        ),
        ("Which domains has he worked in?", "Financial services"),
        (
            "Does he have web penetration testing experience?",
            "Web penetration testing",
        ),
        ("Has he used Microsoft AI Foundry?", "Microsoft Foundry"),
    ],
)
def test_profile_notes_are_answered_without_citations_or_the_model(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    question: str,
    expected: str,
) -> None:
    _fail_if_model_used(monkeypatch)
    monkeypatch.setattr(
        main_module, "_audit_request", lambda *_args, **_kwargs: None
    )

    body = client.post("/api/chat", json={"question": question}).json()

    assert body["cache_type"] == "faq"
    assert expected in body["answer"]
    assert body["sources"] == []
    assert "[S" not in body["answer"]
    assert body["steps"][0]["detail"] == main_module.PROFILE_FAQ_STEP
    assert body["calls_remaining"] == 10


def test_salary_questions_point_visitors_to_priyojit(
    client: TestClient,
) -> None:
    body = client.post(
        "/api/chat", json={"question": "What is his expected salary?"}
    ).json()

    assert body["cache_type"] == "deferral"
    assert "connect with him directly" in body["answer"]
    assert (
        "linkedin.com/in/priyojit-chakraborty-computer-vision"
        in body["answer"]
    )


def test_websocket_streams_stored_answers_word_by_word(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main_module, "_audit_request", lambda *_args, **_kwargs: None
    )
    client.get("/api/session")

    with client.websocket_connect(
        "/api/chat/stream",
        headers={"origin": "http://testserver"},
    ) as websocket:
        websocket.send_json({"question": "What is his notice period?"})
        events = []
        while not events or events[-1]["type"] not in {"complete", "error"}:
            events.append(websocket.receive_json())

    types = [event["type"] for event in events]
    tokens = [event["text"] for event in events if event["type"] == "token"]
    assert types[0] == "step"  # thought process first
    assert len(tokens) > 3  # several chunks, not one block
    assert types[-1] == "complete"
    assert "".join(tokens) == events[-1]["answer"]


@pytest.mark.parametrize(
    "question", ["give me his contact details", "summarize his experience"]
)
def test_relevance_gate_passes_contact_and_summary_requests(
    question: str,
) -> None:
    class NoMatchRetriever:
        def search(self, *_args: object, **_kwargs: object) -> list:
            return []

        def is_resume_related(self, _results: object) -> bool:
            return False  # no similarity or keyword match at all

    decision = main_module.assess_relevance(
        NoMatchRetriever(), question, [0.0], None
    )
    assert decision.related
