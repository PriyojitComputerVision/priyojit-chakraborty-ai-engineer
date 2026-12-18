"""FIFO queue with a dead-letter queue, retries (tenacity), error replies and
the per-answer LLM request tally."""

import asyncio
import time

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import call_tally
from app.agent import ResumeSearchUnavailable, format_passages
from app.key_pool import KeyPool
from app.message_queue import DeadLetter, MessageBroker, QueueFullError
from app.resilience import ModelRetryMiddleware, is_daily_limit, is_transient
from app.usage import reset_provider_exhausted

# --- FIFO queue and dead letters
# ---------------------------------------------------


def test_queue_is_first_in_first_out_across_sessions() -> None:
    async def scenario() -> list[str]:
        started: list[str] = []

        async def handler(record) -> None:
            started.append(record.value)
            await asyncio.sleep(0.01)

        broker = MessageBroker(
            "t", handler, partitions=1, max_queued_per_partition=20
        )
        for value, key in [
            ("a1", "a"),
            ("b1", "b"),
            ("c1", "c"),
            ("a2", "a"),
            ("b2", "b"),
        ]:
            await broker.produce(key, value)
        await asyncio.sleep(0.2)
        return started

    assert asyncio.run(scenario()) == ["a1", "b1", "c1", "a2", "b2"]


def test_parallel_consumers_keep_each_session_in_order() -> None:
    async def scenario() -> tuple[list[str], list[str]]:
        started: list[str] = []
        finished: list[str] = []

        async def handler(record) -> None:
            started.append(record.value)
            await asyncio.sleep(0.03 if record.value == "a1" else 0.005)
            finished.append(record.value)

        broker = MessageBroker(
            "t", handler, partitions=3, max_queued_per_partition=20
        )
        positions = []
        for value, key in [("a1", "a"), ("b1", "b"), ("a2", "a"), ("c1", "c")]:
            _record, ahead = await broker.produce(key, value)
            positions.append(ahead)
        await asyncio.sleep(0.3)
        assert positions == [0, 1, 2, 3]
        return started, finished

    started, finished = asyncio.run(scenario())
    assert started.index("a1") < started.index("b1") < started.index("c1")
    assert finished.index("a1") < finished.index("a2")  # a2 waited for a1
    assert "b1" in finished[:2]  # other sessions were not held up by a1


def test_a_full_queue_rejects_new_records() -> None:
    async def scenario() -> bool:
        async def handler(record) -> None:
            await asyncio.sleep(1)

        broker = MessageBroker(
            "t", handler, partitions=1, max_queued_per_partition=1
        )
        await broker.produce("k", "x")
        await asyncio.sleep(0)  # the consumer takes x
        await broker.produce("k", "y")
        try:
            await broker.produce("k", "z")
        except QueueFullError:
            return True
        return False

    assert asyncio.run(scenario())


def test_failing_records_are_retried_then_dead_lettered() -> None:
    async def scenario() -> tuple[int, list[DeadLetter], dict]:
        attempts = 0
        letters: list[DeadLetter] = []

        async def handler(record) -> None:
            nonlocal attempts
            attempts += 1
            raise ValueError("boom")

        async def on_dead_letter(letter: DeadLetter) -> None:
            letters.append(letter)

        broker = MessageBroker(
            "t",
            handler,
            partitions=1,
            max_attempts=2,
            retry_delay_seconds=0,
            on_dead_letter=on_dead_letter,
        )
        await broker.produce("secret-session", "secret question")
        await asyncio.sleep(0.05)
        return attempts, letters, broker.stats()

    attempts, letters, stats = asyncio.run(scenario())
    assert attempts == 2
    assert [
        (letter.reason, letter.error_type, letter.attempts)
        for letter in letters
    ] == [("failed", "ValueError", 2)]
    assert stats["dead_letter"]["total"] == 1
    assert stats["dead_letter"]["topic"] == "t.dlq"
    shown = str(stats)
    assert "secret" not in shown  # no session id, no question


def test_a_record_that_succeeds_on_retry_is_not_dead_lettered() -> None:
    async def scenario() -> tuple[list[str], int]:
        calls: list[str] = []

        async def handler(record) -> None:
            calls.append(record.value)
            if len(calls) == 1:
                raise RuntimeError("flaky")

        broker = MessageBroker(
            "t", handler, partitions=1, max_attempts=2, retry_delay_seconds=0
        )
        await broker.produce("k", "x")
        await asyncio.sleep(0.05)
        return calls, broker.dead_letter_total

    assert asyncio.run(scenario()) == (["x", "x"], 0)


def test_records_that_waited_too_long_are_dead_lettered_unprocessed() -> None:
    async def scenario() -> tuple[list[str], list[str]]:
        handled: list[str] = []
        reasons: list[str] = []

        async def handler(record) -> None:
            handled.append(record.value)

        async def on_dead_letter(letter: DeadLetter) -> None:
            reasons.append(letter.reason)

        broker = MessageBroker(
            "t",
            handler,
            partitions=1,
            max_age_seconds=60,
            on_dead_letter=on_dead_letter,
        )
        record, _ = await broker.produce("k", "old")
        record.timestamp = time.time() - 120  # waited two minutes
        await asyncio.sleep(0.05)
        return handled, reasons

    assert asyncio.run(scenario()) == ([], ["expired"])


def test_dead_lettered_chat_replies_with_the_agent_down_message(
    monkeypatch,
) -> None:
    released: list[str] = []
    monkeypatch.setattr(
        main_module,
        "_release_session_call",
        lambda _s, sid: released.append(sid),
    )

    class Connection:
        def __init__(self) -> None:
            self.session: dict = {}

    job = main_module.ChatJob(
        connection=Connection(),  # type: ignore[arg-type]
        settings=main_module.Settings(),
        session_id="s1",
        question="q",
        calls_remaining=4,
        redactions={},
        reply=asyncio.Queue(),
    )
    record = main_module.Record("chat.requests", 0, 0, "s1", job)

    async def scenario() -> dict:
        await main_module._dead_letter_chat(
            DeadLetter(record, "failed", "ValueError", 2)
        )
        return await job.reply.get()

    event = asyncio.run(scenario())
    assert event["code"] == "agent_error"
    assert event["message"] == main_module.AGENT_ERROR_MESSAGE
    assert event["calls_remaining"] == 5 and released == ["s1"]


# --- error replies
# ------------------------------------------------------------------


def _daily_429() -> openai.RateLimitError:
    request = httpx.Request(
        "POST", "https://openrouter.ai/api/v1/chat/completions"
    )
    response = httpx.Response(
        429, request=request, text="Rate limit exceeded: free-models-per-day"
    )
    return openai.RateLimitError(
        "Rate limit exceeded: free-models-per-day",
        response=response,
        body=None,
    )


def _minute_429() -> openai.RateLimitError:
    request = httpx.Request(
        "POST", "https://openrouter.ai/api/v1/chat/completions"
    )
    response = httpx.Response(
        429, request=request, text="Rate limit exceeded: try again later"
    )
    return openai.RateLimitError(
        "Rate limit exceeded", response=response, body=None
    )


def test_service_errors_map_to_human_messages_and_codes(monkeypatch) -> None:
    pool = KeyPool(["k1"], 50, fetch_status=None)
    monkeypatch.setattr(main_module, "key_pool", lambda _settings: pool)
    assert main_module._service_error(_daily_429()) == (
        main_module.MODEL_BUSY_MESSAGE,
        "model_busy",
    )
    assert (
        main_module._service_error(ResumeSearchUnavailable("x"))[1]
        == "tool_error"
    )
    assert (
        main_module._service_error(httpx.ConnectError("down"))[1]
        == "service_error"
    )
    assert main_module._service_error(KeyError("bug"))[1] == "agent_error"
    pool.mark_all_exhausted()
    message, code = main_module._service_error(_daily_429())
    assert code == "daily_limit" and "LLM limit" in message
    reset_provider_exhausted()


@pytest.fixture
def client():
    with TestClient(main_module.app, follow_redirects=False) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("error", "status", "code", "message"),
    [
        (
            ResumeSearchUnavailable("db down"),
            503,
            "tool_error",
            "TOOL_ERROR_MESSAGE",
        ),
        (KeyError("bug"), 503, "agent_error", "AGENT_ERROR_MESSAGE"),
        (
            httpx.ConnectError("down"),
            503,
            "service_error",
            "SERVICE_ERROR_MESSAGE",
        ),
    ],
)
def test_rest_chat_failures_are_free_and_human(
    client: TestClient, monkeypatch, error, status, code, message
) -> None:
    monkeypatch.setattr(
        main_module, "record_audit_event", lambda *_a, **_k: None
    )
    settings = main_module.Settings(openrouter_api_key_1="test-key-1")
    monkeypatch.setitem(
        main_module.app.dependency_overrides,
        main_module.get_settings,
        lambda: settings,
    )

    class FakeEmbeddings:
        def embed_query(self, _query: str) -> list[float]:
            return [1.0] * 2048

    class FakeRetriever:
        def __init__(self, *_args: object) -> None:
            pass

        def search(self, _query, query_vector=None):
            return [
                {"content": "Relevant resume passage", "metadata": {"page": 1}}
            ]

        def is_resume_related(self, _results: object) -> bool:
            return True

    class FakeCache:
        def __init__(self, *_args: object) -> None:
            pass

        def lookup(self, _vector):
            return None

        def store(self, *_args: object) -> None:
            return None

    def broken(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(
        main_module, "OpenRouterEmbeddings", lambda **_kwargs: FakeEmbeddings()
    )
    monkeypatch.setattr(main_module, "HybridRetriever", FakeRetriever)
    monkeypatch.setattr(main_module, "SemanticAnswerCache", FakeCache)
    monkeypatch.setattr(
        main_module, "model_budget_available", lambda *_args: True
    )
    monkeypatch.setattr(
        main_module, "_get_resume_agent", lambda *_args: object()
    )
    monkeypatch.setattr(main_module, "_agent_answer", broken)
    before = client.get("/api/session").json()
    response = client.post(
        "/api/chat",
        json={"question": "Which databases has he used in projects?"},
    )
    assert response.status_code == status
    assert response.headers["x-error-code"] == code
    assert response.headers["retry-after"] == str(
        main_module.ERROR_RETRY_SECONDS[code]
    )
    assert response.json()["detail"] == getattr(main_module, message)
    after = client.get("/api/session").json()
    assert after["used"] == before["used"]  # the failed question is free


# --- tenacity
# -----------------------------------------------------------------------


def test_transient_errors_are_retried_but_never_the_daily_limit() -> None:
    assert is_daily_limit(_daily_429()) and not is_transient(_daily_429())
    assert is_transient(_minute_429())
    assert is_transient(httpx.ConnectError("reset"))
    request = httpx.Request("POST", "https://openrouter.ai/x")
    assert is_transient(openai.APIConnectionError(request=request))
    assert not is_transient(ValueError("bad input"))
    response = httpx.Response(400, request=request)
    assert not is_transient(
        openai.BadRequestError("bad", response=response, body=None)
    )


def test_model_retry_middleware_retries_once_and_labels_the_retry() -> None:
    tally = call_tally.start()
    calls = []

    def handler(_request):
        calls.append(1)
        call_tally.record("model")
        if len(calls) == 1:
            raise httpx.ConnectError("reset")
        return "ok"

    assert (
        ModelRetryMiddleware(attempts=2, max_wait=0.01).wrap_model_call(
            None, handler
        )
        == "ok"
    )
    assert tally == {"model": 1, "retry": 1}


def test_model_retry_middleware_does_not_retry_the_daily_limit() -> None:
    calls = []

    async def handler(_request):
        calls.append(1)
        raise _daily_429()

    with pytest.raises(openai.RateLimitError):
        asyncio.run(
            ModelRetryMiddleware(attempts=3, max_wait=0.01).awrap_model_call(
                None, handler
            )
        )
    assert len(calls) == 1


# --- request tally
# ------------------------------------------------------------------


def test_tally_counts_every_level_and_describes_the_cost() -> None:
    tally = call_tally.start()
    pool = KeyPool(["k1", "k2"], 50, fetch_status=None)
    pool.acquire("embedding")
    pool.acquire()
    with call_tally.phase("summary"):
        pool.acquire()
    with call_tally.phase("revision"):
        pool.acquire()
    pool.acquire("key_switch")
    assert tally == {
        "embedding": 1,
        "model": 1,
        "summary": 1,
        "revision": 1,
        "key_switch": 1,
    }
    assert call_tally.describe(tally) == (
        "This answer used 5 free-model requests: 1 embedding, 1 model call, "
        "1 summary, 1 revision, 1 retry on another key."
    )
    assert call_tally.describe({}) == ""


def test_chat_transport_switches_key_on_a_per_minute_429_and_rests_it() -> (
    None
):
    pool = KeyPool(["k1", "k2"], 50, fetch_status=None)
    tally = call_tally.start()
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        if request.headers["Authorization"] == "Bearer k1":
            return httpx.Response(429, text="Rate limit exceeded")
        return httpx.Response(200, json={})

    client = pool.http_client(transport=httpx.MockTransport(handler))
    assert (
        client.post(
            "https://openrouter.ai/api/v1/chat/completions", json={}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "https://openrouter.ai/api/v1/chat/completions", json={}
        ).status_code
        == 200
    )
    assert seen == [
        "Bearer k1",
        "Bearer k2",
        "Bearer k2",
    ]  # k1 rests after its 429
    assert (
        pool.usage().remaining == 100 - 3
    )  # a per-minute 429 doesn't retire the key
    assert tally == {"model": 2, "key_switch": 1}


def test_every_key_refusing_reaches_the_caller_as_429() -> None:
    pool = KeyPool(["k1", "k2", "k3"], 50, fetch_status=None)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429, text="Rate limit exceeded: free-models-per-day"
        )

    client = pool.http_client(transport=httpx.MockTransport(handler))
    response = client.post(
        "https://openrouter.ai/api/v1/chat/completions", json={}
    )
    assert response.status_code == 429
    assert pool.usage().remaining == 0  # all three retired until 00:00 UTC


# --- async search tool
# --------------------------------------------------------------


def test_search_tool_runs_async_with_retries(monkeypatch) -> None:
    from langchain_core.messages import AIMessage
    from langgraph.graph import START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    import app.agent as agent_module
    from app.access_control import VISITOR
    from app.agent import ResumeAgentContext, build_resume_agent
    from app.settings import Settings

    class FlakyRetriever:
        calls = 0

        def search(self, _query: str):
            FlakyRetriever.calls += 1
            if FlakyRetriever.calls == 1:
                raise httpx.ConnectError("db reset")
            return [
                {
                    "content": "Built GraphRAG on Neo4j.",
                    "metadata": {"page": 2},
                }
            ]

    captured: dict = {}
    monkeypatch.setattr(
        agent_module,
        "create_agent",
        lambda **kwargs: captured.update(kwargs) or kwargs,
    )
    build_resume_agent(
        Settings(
            openrouter_api_key_1="x",
            openrouter_key_usage_sync=False,
            tool_retry_attempts=2,
        ),
        FlakyRetriever(),
    )
    (search_tool,) = captured["tools"]
    assert search_tool.coroutine is not None  # native async path
    graph = StateGraph(MessagesState, context_schema=ResumeAgentContext)
    graph.add_node("tools", ToolNode([search_tool], handle_tool_errors=False))
    graph.add_edge(START, "tools")
    call = {"name": "search_resume", "args": {"query": "GraphRAG"}, "id": "c1"}
    result = asyncio.run(
        graph.compile().ainvoke(
            {"messages": [AIMessage(content="", tool_calls=[call])]},
            context=ResumeAgentContext(principal=VISITOR),
        )
    )
    assert "[S1] [Resume page 2]" in result["messages"][-1].content
    assert FlakyRetriever.calls == 2


def test_search_tool_failure_becomes_a_tool_error(monkeypatch) -> None:
    from langchain_core.messages import AIMessage
    from langgraph.graph import START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    import app.agent as agent_module
    from app.access_control import VISITOR
    from app.agent import ResumeAgentContext, build_resume_agent
    from app.settings import Settings

    class DownRetriever:
        def search(self, _query: str):
            raise httpx.ConnectError("db down")

    captured: dict = {}
    monkeypatch.setattr(
        agent_module,
        "create_agent",
        lambda **kwargs: captured.update(kwargs) or kwargs,
    )
    build_resume_agent(
        Settings(
            openrouter_api_key_1="x",
            openrouter_key_usage_sync=False,
            tool_retry_attempts=1,
        ),
        DownRetriever(),
    )
    (search_tool,) = captured["tools"]
    graph = StateGraph(MessagesState, context_schema=ResumeAgentContext)
    graph.add_node("tools", ToolNode([search_tool], handle_tool_errors=False))
    graph.add_edge(START, "tools")
    call = {"name": "search_resume", "args": {"query": "GraphRAG"}, "id": "c1"}
    with pytest.raises(ResumeSearchUnavailable):
        graph.compile().invoke(
            {"messages": [AIMessage(content="", tool_calls=[call])]},
            context=ResumeAgentContext(principal=VISITOR),
        )


def test_passages_are_numbered_and_fenced() -> None:
    text = format_passages(
        [
            {"content": "A", "metadata": {"page": 1}},
            {"content": "B", "metadata": {}},
        ]
    )
    assert text.startswith("[S1] [Resume page 1]\n<resume_passage>")
    assert "[S2] [Resume page ?]" in text
    assert format_passages([]) == "No relevant resume information was found."


def test_summary_prompt_keeps_resume_discussion_only() -> None:
    from app.agent import load_summary_prompt

    prompt = load_summary_prompt()
    assert "{messages}" in prompt
    assert "Leave out everything unrelated to the resume" in prompt
    assert "citation markers" in prompt
