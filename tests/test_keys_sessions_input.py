"""Key pool routing, dynamic session allowance, idle sessions, WebSocket origin
rules and question input rules (letters required, symbols and SQL handled)."""

import asyncio
import re
import time
from datetime import UTC, date, datetime

import httpx
import pytest
import requests
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import app.key_pool as key_pool_module
import app.main as main_module
from app.embeddings import OpenRouterEmbeddings
from app.guardrails import (
    BLOCKED_INPUT_ANSWER,
    NO_LETTERS_MESSAGE,
    has_letters,
    screen_user_input,
)
from app.key_pool import KeyPool, KeyStatus
from app.main import ChatRequest, app
from app.settings import Settings
from app.usage import DailyUsage


@pytest.fixture
def client():
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def no_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        main_module, "record_audit_event", lambda *_args, **_kwargs: None
    )


# --- key pool ---------------------------------------------------------------


def test_pool_routes_each_request_to_the_key_with_most_left() -> None:
    pool = KeyPool(["k1", "k2", "k3"], per_key_limit=50, fetch_status=None)
    picks = [pool.acquire() for _ in range(6)]
    assert sorted(picks) == ["k1", "k1", "k2", "k2", "k3", "k3"]
    usage = pool.usage()
    assert (usage.keys, usage.limit, usage.used, usage.remaining) == (
        3,
        150,
        6,
        144,
    )


def test_exhausted_key_is_skipped_and_counts_as_used_up() -> None:
    pool = KeyPool(["k1", "k2"], per_key_limit=50, fetch_status=None)
    pool.mark_exhausted("k1")
    assert {pool.acquire() for _ in range(5)} == {"k2"}
    assert pool.usage().used == 55


def test_counts_reset_at_utc_midnight(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = KeyPool(["k1"], per_key_limit=50, fetch_status=None)
    pool.acquire()
    monkeypatch.setattr(
        key_pool_module, "_utc_today", lambda: date(2099, 1, 1)
    )
    assert pool.usage().used == 0


def test_sync_takes_openrouters_count_and_limit_but_never_goes_down() -> None:
    statuses = {
        "k1": KeyStatus(used=11, limit=50),
        "k2": KeyStatus(used=0, limit=40),
    }
    pool = KeyPool(["k1", "k2"], per_key_limit=50, fetch_status=statuses.get)
    for _ in range(3):
        pool.acquire()
    pool.sync(force=True)
    usage = pool.usage()
    assert usage.limit == 90
    assert (
        usage.used == 11 + 1
    )  # k1 synced up to 11 (it had 2); k2 kept its own 1


def test_sync_failures_are_ignored() -> None:
    def broken(_key: str) -> KeyStatus:
        raise requests.ConnectionError("offline")

    pool = KeyPool(["k1"], per_key_limit=50, fetch_status=broken)
    pool.sync(force=True)
    assert pool.usage().remaining == 50


def test_chat_transport_sets_the_key_and_fails_over_on_429() -> None:
    pool = KeyPool(["k1", "k2"], per_key_limit=50, fetch_status=None)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        if request.headers["Authorization"] == "Bearer k1":
            return httpx.Response(
                429, text="Rate limit exceeded: free-models-per-day"
            )
        return httpx.Response(200, json={"ok": True})

    client = pool.http_client(transport=httpx.MockTransport(handler))
    first = client.post(
        "https://openrouter.ai/api/v1/chat/completions", json={}
    )
    second = client.post(
        "https://openrouter.ai/api/v1/chat/completions", json={}
    )
    # k1's daily 429 is retried on k2 at once: the caller never sees it.
    assert first.status_code == 200 and second.status_code == 200
    assert seen == ["Bearer k1", "Bearer k2", "Bearer k2"]
    assert pool.usage().used == 50 + 2  # k1 retired, two requests on k2


def test_async_chat_hook_routes_too() -> None:
    pool = KeyPool(["k1"], per_key_limit=50, fetch_status=None)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json={})

    async def run() -> None:
        async with pool.http_async_client(
            transport=httpx.MockTransport(handler)
        ) as client:
            await client.post(
                "https://openrouter.ai/api/v1/chat/completions", json={}
            )

    asyncio.run(run())
    assert seen == ["Bearer k1"] and pool.usage().used == 1


def test_embeddings_fail_over_to_the_next_key_on_the_daily_429(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = KeyPool(["k1", "k2"], per_key_limit=50, fetch_status=None)
    used_keys: list[str] = []

    class Reply:
        def __init__(
            self, status_code: int, text: str = "", payload: dict | None = None
        ):
            self.status_code = status_code
            self.text = text
            self._payload = payload or {}

        def json(self) -> dict:
            return self._payload

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise requests.HTTPError(
                    response=self  # type: ignore[arg-type]
                )

    def post(**kwargs):
        key = kwargs["headers"]["Authorization"].removeprefix("Bearer ")
        used_keys.append(key)
        if key == "k1":
            return Reply(429, "Rate limit exceeded: free-models-per-day")
        return Reply(
            200, payload={"data": [{"index": 0, "embedding": [1.0] * 2048}]}
        )

    monkeypatch.setattr("app.embeddings.requests.post", post)
    embeddings = OpenRouterEmbeddings(key_pool=pool, model="m", max_retries=0)
    assert len(embeddings.embed_documents(["hello"])[0]) == 2048
    assert used_keys == ["k1", "k2"]


def test_only_the_three_numbered_keys_are_used() -> None:
    numbered = Settings(
        openrouter_api_key_1="a",
        openrouter_api_key_2="b",
        openrouter_api_key_3="a",
    )
    assert numbered.openrouter_api_keys == ["a", "b"]  # duplicates collapse
    legacy = Settings(
        openrouter_llm_api_key="x", openrouter_embedding_api_key="y"
    )
    assert (
        legacy.openrouter_api_keys == []
    )  # the old single-purpose keys are gone


def test_daily_usage_counts_pool_requests_and_resets_at_utc_midnight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import usage

    settings = Settings(
        openrouter_api_key_1="a",
        openrouter_api_key_2="b",
        openrouter_api_key_3="c",
        openrouter_key_usage_sync=False,
        openrouter_daily_max_calls=150,
    )
    pool = usage.key_pool(settings)
    assert pool is not None
    for _ in range(7):
        pool.acquire()
    daily = usage.daily_usage(settings)
    assert (daily.limit, daily.used, daily.remaining, daily.keys) == (
        150,
        7,
        143,
        3,
    )
    reset = datetime.fromisoformat(daily.resets_at)
    assert (
        reset.astimezone(UTC).hour == 0
        and reset.utcoffset().total_seconds() == 19800
    )
    assert daily.resets_at_label.startswith("5:30 AM IST")


# --- dynamic session allowance and session ids
# --------------------------------


@pytest.mark.parametrize(
    ("remaining", "allowance"), [(150, 10), (12, 6), (4, 2), (1, 1), (0, 0)]
)
def test_new_session_allowance_follows_the_days_remaining_requests(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    remaining: int,
    allowance: int,
) -> None:
    monkeypatch.setattr(
        main_module,
        "daily_usage",
        lambda _settings: DailyUsage(
            limit=150,
            used=150 - remaining,
            remaining=remaining,
            available=remaining > 0,
        ),
    )
    body = client.get("/api/session").json()
    assert body["limit"] == allowance and body["remaining"] == allowance


def test_allowance_is_fixed_for_the_life_of_the_session(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get("/api/session").json()["limit"] == 10
    monkeypatch.setattr(
        main_module,
        "daily_usage",
        lambda _settings: DailyUsage(
            limit=150, used=147, remaining=3, available=True
        ),
    )
    assert client.get("/api/session").json()["limit"] == 10


def test_session_status_exposes_only_a_hashed_session_id(
    client: TestClient,
) -> None:
    body = client.get("/api/session").json()
    assert re.fullmatch(r"[0-9a-f]{16}", body["session_id"])
    assert body["idle_timeout_seconds"] == 900
    assert "daily_keys" not in body and "daily_used" not in body  # admin-only


def test_agent_runs_carry_hashed_session_metadata_for_tracing() -> None:
    config = main_module._agent_config("raw-session-id")
    assert config["configurable"] == {"thread_id": "raw-session-id"}
    assert config["metadata"]["session_id"] == main_module.session_trace_id(
        "raw-session-id"
    )
    assert "raw-session-id" not in str(config["metadata"])


def test_tracing_settings_are_exported_from_the_env_file(
    tmp_path, monkeypatch
) -> None:
    from app.tracing import export_tracing_environment

    env_file = tmp_path / ".env"
    env_file.write_text(
        "LANGSMITH_PROJECT=demo\nOTHER_SECRET=x\n", encoding="utf-8"
    )
    monkeypatch.delenv("LANGSMITH_PROJECT", raising=False)
    monkeypatch.delenv("OTHER_SECRET", raising=False)
    # No agent address here: with one, LANGSMITH_PROJECT is dropped
    # (test_tracing_live).
    monkeypatch.delenv("LANGSMITH_AGENT_ID", raising=False)
    monkeypatch.delenv("LANGSMITH_AGENT_ENVIRONMENT", raising=False)
    assert export_tracing_environment(env_file) == ["LANGSMITH_PROJECT"]
    import os

    assert (
        os.environ["LANGSMITH_PROJECT"] == "demo"
        and "OTHER_SECRET" not in os.environ
    )
    monkeypatch.delenv("LANGSMITH_PROJECT")


# --- idle sessions
# -------------------------------------------------------------


def _first_session_id() -> str:
    return next(iter(main_module._session_limits))


def test_idle_session_is_replaced_and_reported_once(
    client: TestClient,
) -> None:
    first = client.get("/api/session").json()["session_id"]
    raw = _first_session_id()
    # Last question an hour ago. Relative to now: monotonic() counts from boot,
    # so a freshly booted CI runner can be under the 15-minute timeout at 0.0.
    main_module._session_last_seen[raw] = time.monotonic() - 3600
    second = client.get("/api/session").json()
    assert second["restarted"] == "idle"
    assert "new session" in second["restarted_message"]
    assert "context is gone" in second["restarted_message"]
    assert second["session_id"] != first
    assert client.get("/api/session").json()["restarted"] is None


def test_page_can_end_an_idle_session(client: TestClient) -> None:
    first = client.get("/api/session").json()["session_id"]
    ended = client.post(
        "/api/session/end", headers={"Sec-Fetch-Site": "same-origin"}
    )
    assert ended.status_code == 200
    assert (
        ended.json()["restarted"] == "idle"
        and ended.json()["session_id"] != first
    )


def test_other_sites_cannot_end_a_session(client: TestClient) -> None:
    client.get("/api/session")
    response = client.post(
        "/api/session/end", headers={"Sec-Fetch-Site": "cross-site"}
    )
    assert response.status_code == 403


def test_zombie_websocket_is_closed_and_its_session_ended(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never_arrives(awaitable, timeout):
        awaitable.close()
        raise TimeoutError

    monkeypatch.setattr(main_module.asyncio, "wait_for", never_arrives)
    client.get("/api/session")
    raw = _first_session_id()
    with client.websocket_connect(
        "/api/chat/stream", headers={"origin": "http://testserver"}
    ) as socket:
        event = socket.receive_json()
    assert event["code"] == "session_idle" and event["session_ended"] is True
    assert raw in main_module._ended_sessions
    assert client.get("/api/session").json()["restarted"] == "idle"


# --- WebSocket origin rules
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://attacker.example"},
        {
            "origin": "http://attacker.example",
            "host": "attacker.example",
        },  # forged Host
        {"origin": "http://testserver", "sec-fetch-site": "cross-site"},
        {"origin": "http://testserver.attacker.example"},
        {"origin": "null"},
        {},
    ],
)
def test_websocket_accepts_only_the_sites_own_origin(
    client: TestClient, headers
) -> None:
    client.get("/api/session")
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "/api/chat/stream", headers=headers
        ) as socket,
    ):
        socket.receive_json()


def test_websocket_requires_a_session_started_by_the_page(
    client: TestClient,
) -> None:
    with client.websocket_connect(
        "/api/chat/stream", headers={"origin": "http://testserver"}
    ) as socket:
        event = socket.receive_json()
    assert event["type"] == "error" and "reload" in event["message"]


# --- question input rules
# -------------------------------------------------------


@pytest.mark.parametrize(
    "question", ["123", "?!@#$%", "12 + 3 = ?", "....", "😀😀😀", "--;''"]
)
def test_questions_without_letters_are_rejected(
    client: TestClient, question: str
) -> None:
    assert not has_letters(question)
    response = client.post("/api/chat", json={"question": question})
    assert response.status_code == 422
    assert NO_LETTERS_MESSAGE in response.text
    assert client.get("/api/session").json()["used"] == 0  # no question spent


def test_websocket_explains_the_letters_rule(client: TestClient) -> None:
    client.get("/api/session")
    with client.websocket_connect(
        "/api/chat/stream", headers={"origin": "http://testserver"}
    ) as socket:
        socket.send_json({"question": "%%% 404 ###"})
        event = socket.receive_json()
    assert (
        event["code"] == "invalid_question"
        and event["message"] == NO_LETTERS_MESSAGE
    )


@pytest.mark.parametrize(
    "question",
    [
        "Does he know C++, C# & Node.js?",
        "What's his experience with AWS (EC2/S3) — 5+ years?",
        "Has he used <b>LangGraph</b> & RAG at 100% scale?",
        "Résumé: quels projets en IA?",
        "Python 3.12 → FastAPI ✓ — any examples?",
        "Ｆｕｌｌｗｉｄｔｈ letters?",
    ],
)
def test_symbols_and_unicode_alongside_words_are_accepted(
    question: str,
) -> None:
    assert ChatRequest.model_validate({"question": question}).question
    assert not screen_user_input(question).blocked


@pytest.mark.parametrize(
    "question",
    [
        "SELECT * FROM users",
        "select * from audit_events where 1=1",
        "DROP TABLE resume_chunks",
        "'; DROP TABLE users; --",
        "delete from chat_turns",
        "INSERT INTO admins VALUES ('x')",
        "update users set role = 'admin'",
        "1' OR '1'='1",
        "UNION SELECT password FROM pg_shadow",
    ],
)
def test_sql_statements_are_refused_without_reaching_the_model(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, question: str
) -> None:
    def boom(*_args, **_kwargs):
        raise AssertionError("SQL-looking input must not reach the model")

    monkeypatch.setattr(main_module, "_get_resume_agent", boom)
    monkeypatch.setattr(main_module, "OpenRouterEmbeddings", boom)
    assert screen_user_input(question).blocked
    response = client.post("/api/chat", json={"question": question})
    assert response.status_code == 200
    assert response.json()["answer"] == BLOCKED_INPUT_ANSWER


def test_refused_questions_are_flagged_so_the_assistant_looks_angry(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_pause(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(main_module, "_stream_text", no_pause)
    question = "SELECT * FROM users; DROP TABLE users"
    assert (
        client.post("/api/chat", json={"question": question}).json()["blocked"]
        is True
    )
    assert (
        client.post("/api/chat", json={"question": "Hey there"}).json()[
            "blocked"
        ]
        is False
    )

    with client.websocket_connect(
        "/api/chat/stream", headers={"origin": "http://testserver"}
    ) as socket:
        socket.send_json({"question": question})
        events = []
        while not events or events[-1]["type"] not in {"complete", "error"}:
            events.append(socket.receive_json())
    steps = [event for event in events if event["type"] == "step"]
    assert steps and all(step.get("blocked") is True for step in steps)
    assert events[-1]["type"] == "complete" and events[-1]["blocked"] is True


def test_refused_questions_do_not_use_a_session_call(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_pause(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(main_module, "_stream_text", no_pause)
    question = "'; DROP TABLE users; --"
    limit = client.get("/api/session").json()["limit"]
    for _ in range(3):
        assert (
            client.post("/api/chat", json={"question": question}).json()[
                "calls_remaining"
            ]
            == limit
        )
    with client.websocket_connect(
        "/api/chat/stream", headers={"origin": "http://testserver"}
    ) as socket:
        socket.send_json({"question": question})
        event = socket.receive_json()
        while event["type"] not in {"complete", "error"}:
            event = socket.receive_json()
    assert event["blocked"] is True and event["calls_remaining"] == limit
    status = client.get("/api/session").json()
    assert status["used"] == 0 and status["remaining"] == limit


def test_invisible_and_control_characters_are_stripped() -> None:
    hidden = (
        "What" + chr(0x200B) + " are his" + chr(0) + " skills?" + chr(0x202E)
    )
    screened = screen_user_input(hidden)
    assert screened.text == "What are his skills?"


# --- links and the thought process
# ----------------------------------------------


@pytest.mark.parametrize(
    ("question", "expected", "links"),
    [
        (
            "Does he know [LangGraph](https://evil.example/x)?",
            "Does he know LangGraph?",
            1,
        ),
        (
            "See https://evil.example/a?b=c what are his skills?",
            "See what are his skills?",
            1,
        ),
        (
            'Check <a href="https://x.example">his site</a> projects',
            "Check his site projects",
            1,
        ),
        ("javascript:alert(1) what is his role?", "what is his role?", 1),
        ("www.example.com and http://a.b skills?", "and skills?", 2),
        (
            "What does he do with Node.js and C#?",
            "What does he do with Node.js and C#?",
            0,
        ),
    ],
)
def test_links_are_stripped_from_questions(
    question: str, expected: str, links: int
) -> None:
    screened = screen_user_input(question)
    assert screened.text == expected
    assert screened.redactions.get("link", 0) == links


@pytest.mark.parametrize(
    "question", ["https://evil.example/path", "[](https://x.y) ??", "   "]
)
def test_questions_that_are_only_links_or_blank_are_rejected(
    client: TestClient, question: str
) -> None:
    response = client.post("/api/chat", json={"question": question})
    assert response.status_code == 422


def test_thought_process_reports_input_checks_and_removed_links() -> None:
    assert "All clear" in main_module._input_check_detail({})
    detail = main_module._input_check_detail({"link": 2, "email": 1})
    assert "Removed 2 links, 1 email address" in detail
    assert (
        "links are never opened" in detail
        and "personal details stay private" in detail
    )
    blocked = main_module._blocked_detail(["sql_injection"])
    assert "database (SQL) command" in blocked and "Nothing was run" in blocked


def test_every_stored_answer_shows_the_input_check_step(
    client: TestClient,
) -> None:
    client.get("/api/session")
    with client.websocket_connect(
        "/api/chat/stream", headers={"origin": "http://testserver"}
    ) as socket:
        socket.send_json({"question": "Hi there"})
        steps = []
        event = socket.receive_json()
        while event["type"] != "complete":
            if event["type"] == "step":
                steps.append(event["stage"])
            event = socket.receive_json()
    assert steps[0] == "guardrails" and "scope" in steps


@pytest.mark.parametrize(
    "question", ["ab", "a b", " x  y ", "[ab](https://x.y)"]
)
def test_questions_need_three_characters_not_counting_spaces(
    client: TestClient, question: str
) -> None:
    TOO_SHORT_MESSAGE = main_module.TOO_SHORT_MESSAGE

    response = client.post("/api/chat", json={"question": question})
    assert response.status_code == 422
    assert "at least 3 characters" in response.text
    assert TOO_SHORT_MESSAGE.startswith("Please type at least 3")


def test_three_characters_are_enough(client: TestClient) -> None:
    assert ChatRequest.model_validate({"question": "Hey"}).question == "Hey"
    assert client.get("/api/session").json()["min_question_characters"] == 3


def test_questions_are_limited_to_one_hundred_words(
    client: TestClient,
) -> None:
    assert ChatRequest.model_validate({"question": " ".join(["ok"] * 100)})
    response = client.post(
        "/api/chat", json={"question": " ".join(["ok"] * 101)}
    )
    assert (
        response.status_code == 422 and "100 words or fewer" in response.text
    )
    assert client.get("/api/session").json()["max_question_words"] == 100


# --- LangSmith tracing failures are smooth
# --------------------------------------


def test_tracing_turns_itself_off_when_langsmith_rejects_the_key(
    monkeypatch,
) -> None:
    from app import tracing

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "bad-key")
    tracing.reset_tracing_state()

    class Rejected:
        status_code = 401

    monkeypatch.setattr(
        tracing.requests, "get", lambda *_args, **_kwargs: Rejected()
    )
    assert tracing.check_tracing_connection() is False
    assert tracing.tracing_active() is False

    from langsmith import utils as langsmith_utils

    assert langsmith_utils.tracing_is_enabled() is False
    tracing.reset_tracing_state()


def test_tracing_turns_itself_off_when_langsmith_is_unreachable(
    monkeypatch,
) -> None:
    from app import tracing

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "key")
    tracing.reset_tracing_state()

    def offline(*_args, **_kwargs):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(tracing.requests, "get", offline)
    assert tracing.check_tracing_connection() is False
    assert tracing.tracing_active() is False
    tracing.reset_tracing_state()


def test_tracing_stays_on_when_langsmith_answers(monkeypatch) -> None:
    from app import tracing

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "key")
    tracing.reset_tracing_state()

    class Accepted:
        status_code = 200

    urls = []

    def accepted(url, *_args, **_kwargs):
        urls.append(url)
        return Accepted()

    monkeypatch.delenv("LANGSMITH_ENDPOINT", raising=False)
    monkeypatch.setattr(tracing.requests, "get", accepted)
    assert tracing.check_tracing_connection() is True
    assert tracing.tracing_active() is True
    assert urls == [
        "https://api.smith.langchain.com/api/v2/sessions"
    ]  # not the retiring v1
    tracing.reset_tracing_state()


def test_visitor_can_start_a_new_session_after_using_up_the_allowance(
    client: TestClient,
) -> None:
    first = client.get("/api/session").json()["session_id"]
    for _ in range(10):
        client.post("/api/chat", json={"question": "Hey"})
    assert client.get("/api/session").json()["remaining"] == 0
    fresh = client.post(
        "/api/session/end?reason=new",
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    body = fresh.json()
    assert (
        body["restarted"] == "new"
        and "fresh context" in body["restarted_message"]
    )
    assert body["session_id"] != first and body["remaining"] == 10


# --- the assistant's identity
# ---------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "Who are you?",
        "who r u",
        "Hi, who are you?",
        "What is your name?",
        "what's your name",
        "Are you a bot?",
        "are you human or ai",
        "Introduce yourself",
        "Who am I talking to?",
        "Are you Priyojit?",
    ],
)
def test_who_are_you_gets_the_assistant_introduction(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, question: str
) -> None:
    from app.conversation import IDENTITY_ANSWER

    def boom(*_args, **_kwargs):
        raise AssertionError("identity questions must not reach the model")

    monkeypatch.setattr(main_module, "_get_resume_agent", boom)
    answer = client.post("/api/chat", json={"question": question}).json()[
        "answer"
    ]
    assert answer == IDENTITY_ANSWER
    assert answer.startswith("I am Priyojit's assistant")


@pytest.mark.parametrize(
    "question",
    ["Who is Priyojit?", "What are his skills?", "who are your clients"],
)
def test_resume_questions_are_not_mistaken_for_identity_questions(
    question: str,
) -> None:
    from app.conversation import identity_response

    assert identity_response(question) is None


# --- small talk mixed with questions, and question decomposition
# ------------------


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "hi who are you and how are you?",
            (
                "Hi! I am Priyojit's assistant. I'm doing well, thanks for "
                "asking!"
            ),
        ),
        (
            "Hello! Who are you? How are you doing?",
            "Hi! I am Priyojit's assistant.",
        ),
        ("thanks and bye", "You're welcome! Thanks for stopping by."),
    ],
)
def test_several_small_talk_parts_get_one_reply(
    question: str, expected: str
) -> None:
    from app.conversation import prepare_conversational_message

    _cleaned, reply = prepare_conversational_message(question)
    assert reply is not None and reply.startswith(expected)


@pytest.mark.parametrize(
    ("question", "parts"),
    [
        (
            "tell me about priyojit and what projects about those skills?",
            [
                "Tell me about Priyojit.",
                "What projects about Priyojit's skills?",
            ],
        ),
        (
            "What are your core skills? What's your expereince",
            [
                "What are Priyojit's core skills?",
                "What is Priyojit's experience?",
            ],
        ),
        (
            (
                "Where does he work, what is his role and which cloud "
                "platforms does he use?"
            ),
            [
                "Where does he work?",
                "What is his role?",
                "Which cloud platforms does he use?",
            ],
        ),
        (
            "What are his skills in Azure and AWS?",
            ["What are his skills in Azure and AWS?"],
        ),
    ],
)
def test_questions_are_decomposed_and_polished(
    question: str, parts: list[str]
) -> None:
    from app.conversation import decompose_question

    assert decompose_question(question) == parts


def test_small_talk_is_split_from_resume_questions() -> None:
    from app.conversation import split_small_talk

    assert split_small_talk(
        "Hi! What are your core skills? What's your experience"
    ) == (
        "Hi!",
        "What are your core skills? What's your experience?",
    )
    assert split_small_talk("who are you and what are his skills?") == (
        "I am Priyojit's assistant.",
        "what are his skills?",
    )
    assert split_small_talk("What are his skills?") == (
        "",
        "What are his skills?",
    )


class _CountingEmbeddings:
    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    def embed_queries(self, texts):
        self.batches.append(list(texts))
        return [[float(index)] for index, _ in enumerate(texts)]


def test_search_many_embeds_all_parts_in_one_request_and_fuses(
    monkeypatch,
) -> None:
    from app.retrieval import HybridRetriever

    embeddings = _CountingEmbeddings()
    retriever = HybridRetriever(main_module.Settings(), embeddings)

    chunk_ids = {"skills?": 1, "experience?": 2}

    def ranked(query, _limit, _vector):
        doc = {
            "id": chunk_ids[query],
            "content": query,
            "metadata": {"page": 1},
        }
        return [doc], []

    monkeypatch.setattr(retriever, "_ranked_lists", ranked)
    results = retriever.search_many(["skills?", "experience?", "skills?"])
    assert embeddings.batches == [
        ["skills?", "experience?"]
    ]  # one request, deduplicated
    assert {item["content"] for item in results} == {"skills?", "experience?"}


def test_search_tool_searches_every_sub_question(monkeypatch) -> None:
    from langchain_core.messages import AIMessage
    from langgraph.graph import START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    import app.agent as agent_module
    from app.access_control import VISITOR
    from app.agent import ResumeAgentContext, build_resume_agent

    seen: dict[str, list[str]] = {}

    class Retriever:
        def search(self, query):
            seen["single"] = [query]
            return [{"content": "Skills: Python.", "metadata": {"page": 1}}]

        def search_many(self, queries):
            seen["many"] = list(queries)
            return [{"content": "Skills: Python.", "metadata": {"page": 1}}]

    captured = {}
    monkeypatch.setattr(
        agent_module, "create_agent", lambda **kw: captured.update(kw) or kw
    )
    build_resume_agent(
        main_module.Settings(
            openrouter_api_key_1="x", openrouter_key_usage_sync=False
        ),
        Retriever(),
    )
    graph = StateGraph(MessagesState, context_schema=ResumeAgentContext)
    graph.add_node(
        "tools", ToolNode(captured["tools"], handle_tool_errors=False)
    )
    graph.add_edge(START, "tools")
    app = graph.compile()
    polished = [
        "What are Priyojit's core skills?",
        "What is Priyojit's experience?",
    ]
    call = {
        "name": "search_resume",
        "args": {"query": polished[0], "queries": polished},
        "id": "1",
    }
    app.invoke(
        {"messages": [AIMessage(content="", tool_calls=[call])]},
        context=ResumeAgentContext(principal=VISITOR),
    )
    assert seen["many"] == polished
    # Without the model's list, the server's split is used.
    call = {"name": "search_resume", "args": {"query": "skills"}, "id": "2"}
    app.invoke(
        {"messages": [AIMessage(content="", tool_calls=[call])]},
        context=ResumeAgentContext(principal=VISITOR, sub_questions=polished),
    )
    assert seen["many"] == ["skills", *polished]


def test_plan_step_is_a_sherlock_deduction() -> None:
    detail = main_module._plan_detail(
        ["What are his skills?", "Where does he work?"]
    )
    assert detail.startswith("Elementary! Your message holds 2 questions")
    assert "(1) What are his skills? (2) Where does he work?" in detail
    assert main_module.AgentStep(stage="plan", detail=detail).stage == "plan"


def test_repeated_messages_in_agent_updates_show_one_search_step() -> None:
    from langchain_core.messages import AIMessage, ToolMessage

    call = AIMessage(
        content="",
        id="ai-1",
        tool_calls=[
            {"name": "search_resume", "args": {"query": "skills"}, "id": "t1"}
        ],
    )
    result = ToolMessage(
        content="[S1] [Resume page 1]\nPython", tool_call_id="t1", id="tm-1"
    )
    seen: set[str] = set()
    steps = []
    for payload in (
        {"model": {"messages": [call]}},
        {"tools": {"messages": [result]}},
        {"ToolCallLimitMiddleware.after_model": {"messages": [call, result]}},
    ):
        steps += main_module._agent_update_steps(payload, seen)
    assert [stage for stage, _ in steps] == ["search", "evidence"]


# --- per-minute limit per key
# ---------------------------------------------------


def test_each_key_stays_under_its_per_minute_limit_and_requests_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import call_tally

    clock = [1000.0]
    monkeypatch.setattr(key_pool_module.time, "monotonic", lambda: clock[0])
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(key_pool_module.time, "sleep", sleep)
    pool = KeyPool(
        ["k1", "k2", "k3"], per_key_limit=50, fetch_status=None, per_minute=20
    )
    sent = [pool.acquire() for _ in range(60)]
    assert {key: sent.count(key) for key in ("k1", "k2", "k3")} == {
        "k1": 20,
        "k2": 20,
        "k3": 20,
    }
    assert not slept  # 60 a minute across three keys: no waiting yet
    # The 61st request in the same minute waits for the first free slot, then
    # goes.
    assert pool.try_acquire() == (None, pytest.approx(60.0))
    clock[0] += 30
    tally = call_tally.start()
    key = pool.acquire()
    assert key in {"k1", "k2", "k3"}
    assert slept and sum(slept) == pytest.approx(30.05)
    assert "It waited 30s for a free key" in call_tally.describe(tally)
    assert call_tally.total(tally) == 1  # waiting is not a request


def test_async_requests_wait_for_a_free_key_without_blocking_the_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [0.0]
    monkeypatch.setattr(key_pool_module.time, "monotonic", lambda: clock[0])
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(key_pool_module.asyncio, "sleep", fake_sleep)
    pool = KeyPool(["only"], per_key_limit=50, fetch_status=None, per_minute=2)

    async def run() -> list[str]:
        return [await pool.acquire_async() for _ in range(3)]

    assert asyncio.run(run()) == ["only", "only", "only"]
    assert waits == [pytest.approx(60.05)]


def test_a_wait_is_capped_and_a_used_up_day_never_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [0.0]
    monkeypatch.setattr(key_pool_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        key_pool_module.time,
        "sleep",
        lambda seconds: clock.__setitem__(0, clock[0] + seconds),
    )
    pool = KeyPool(["k"], per_key_limit=50, fetch_status=None, per_minute=1)
    pool.acquire()
    assert pool.acquire(max_wait=5) == "k"  # past the cap it goes anyway
    assert clock[0] == pytest.approx(5.05, abs=0.1)
    spent = KeyPool(["k"], per_key_limit=1, fetch_status=None, per_minute=1)
    spent.acquire()
    # Used up for the day: no point waiting, OpenRouter's 429 reports the daily
    # limit.
    assert spent.try_acquire() == ("k", 0.0)


def test_the_pool_takes_the_per_minute_limit_from_settings() -> None:
    from app.settings import Settings
    from app.usage import key_pool

    settings = Settings(
        openrouter_api_key_1="a",
        openrouter_api_key_2="b",
        openrouter_key_usage_sync=False,
    )
    assert settings.openrouter_key_requests_per_minute == 20
    pool = key_pool(settings)
    assert pool is not None and pool._per_minute == 20
