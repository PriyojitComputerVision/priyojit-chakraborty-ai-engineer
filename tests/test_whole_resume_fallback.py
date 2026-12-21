"""Embeddings down: answer from the whole resume (all chunks, in order)."""

from typing import Any, Self

import httpx
import pytest

import app.main as main_module
import app.retrieval as retrieval_module
from app.embeddings import EmbeddingConfigurationError
from app.retrieval import (
    WHOLE_RESUME_MAX_CHUNKS,
    EmbeddingsUnavailable,
    HybridRetriever,
    embeddings_unavailable,
)
from app.settings import Settings

CHUNKS = [
    {"id": n, "content": f"chunk {n}", "metadata": {"page": page}}
    for n, page in ((1, 1), (2, 1), (3, 2), (4, 2))
]


def _http_error(status: int, body: str) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")
    response = httpx.Response(status, text=body, request=request)
    return httpx.HTTPStatusError(body, request=request, response=response)


@pytest.mark.parametrize(
    "error",
    [
        _http_error(400, "DEGRADED function cannot be invoked"),
        _http_error(504, "Worker upstream fetch timed out"),
        httpx.ReadTimeout("timed out"),
        ValueError("The embedding service returned an empty vector."),
        EmbeddingsUnavailable("down"),
    ],
)
def test_embedding_service_failures_count_as_down(error: Exception) -> None:
    assert embeddings_unavailable(error)


@pytest.mark.parametrize(
    "error",
    [
        _http_error(429, "Rate limit exceeded: free-models-per-day"),
        _http_error(429, "Rate limit exceeded"),
        EmbeddingConfigurationError("no key"),
    ],
)
def test_limits_and_configuration_keep_their_own_replies(
    error: Exception,
) -> None:
    assert not embeddings_unavailable(error)


def test_query_vector_or_none() -> None:
    class Down:
        def embed_query(self, _text: str) -> list[float]:
            raise _http_error(400, "DEGRADED function cannot be invoked")

    class DailyLimit:
        def embed_query(self, _text: str) -> list[float]:
            raise _http_error(429, "free-models-per-day")

    assert main_module.query_vector_or_none(Down(), "skills?") is None
    retrieval_module._embeddings_down_until = 0.0  # breaker closed again
    with pytest.raises(httpx.HTTPStatusError):
        main_module.query_vector_or_none(DailyLimit(), "skills?")


def test_relevance_gate_steps_aside_when_embeddings_fail() -> None:
    class Retriever:
        def search(self, *_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
            raise EmbeddingsUnavailable("down")

    decision = main_module.assess_relevance(
        Retriever(), "What is his role?", [0.0], None
    )
    assert decision is main_module.WHOLE_RESUME_DECISION
    assert decision.related


def test_retriever_raises_embeddings_unavailable() -> None:
    class Down:
        def embed_query(self, _text: str) -> list[float]:
            raise _http_error(400, "DEGRADED function cannot be invoked")

    retriever = HybridRetriever(Settings(), Down())
    with pytest.raises(EmbeddingsUnavailable):
        retriever.search("GraphRAG")
    with pytest.raises(EmbeddingsUnavailable):
        retriever.search_many(["GraphRAG", "AlloyDB"])


@pytest.fixture(autouse=True)
def _no_cached_chunks():
    retrieval_module.clear_whole_resume_cache()
    yield
    retrieval_module.clear_whole_resume_cache()


class _Result:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.rows


def _counting_database(
    monkeypatch: pytest.MonkeyPatch, rows: list[tuple[Any, ...]]
) -> list[str]:
    queries: list[str] = []

    def execute(_connection: Any, sql: str, _params: Any) -> _Result:
        queries.append(sql)
        return _Result(rows)

    monkeypatch.setattr(
        retrieval_module, "connect", lambda _u: _FakeConnection()
    )
    monkeypatch.setattr(retrieval_module, "guarded_execute", execute)
    return queries


def test_chunks_are_cached_until_the_embeddings_are_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queries = _counting_database(monkeypatch, _rows(4))

    class Embeddings:
        def embed_query(self, _text: str) -> list[float]:
            return [0.1] * 2048

    retriever = HybridRetriever(Settings(), Embeddings())
    first = retriever.whole_resume("role")
    first[0]["content"] = "changed by a caller"  # callers get copies
    second = retriever.whole_resume("skills")
    assert len(queries) == 1  # one Postgres read for both
    assert [doc["id"] for doc in second] == [1, 2, 3, 4]
    assert second[0]["content"] == "chunk 1"
    # The embeddings work again: the cached chunks are dropped.
    retriever._embed("role")
    retriever.whole_resume("role")
    assert len(queries) == 2


def test_a_working_embedding_up_front_clears_the_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queries = _counting_database(monkeypatch, _rows(4))

    class Up:
        def embed_query(self, _text: str) -> list[float]:
            return [0.1] * 2048

    HybridRetriever(Settings(), None).whole_resume("role")
    assert main_module.query_vector_or_none(Up(), "role") is not None
    HybridRetriever(Settings(), None).whole_resume("role")
    assert len(queries) == 2


def test_reindexing_clears_the_cached_chunks() -> None:
    import inspect

    from app import index_sync

    source = inspect.getsource(index_sync)
    assert "clear_whole_resume_cache()" in source


class _FakeConnection:
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _rows(count: int) -> list[tuple[Any, ...]]:
    return [
        (n, f"chunk {n}", {"page": 1 + n // 3, "chunk_index": n})
        for n in range(1, count + 1)
    ]


@pytest.mark.parametrize("count", [1, 4, WHOLE_RESUME_MAX_CHUNKS])
def test_whole_resume_returns_every_chunk_in_order(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    queries: list[str] = []

    class Result:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self.rows = rows

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self.rows

    def execute(_connection: Any, sql: str, _params: Any) -> Result:
        queries.append(sql)
        return Result(_rows(count))

    monkeypatch.setattr(
        retrieval_module, "connect", lambda _u: _FakeConnection()
    )
    monkeypatch.setattr(retrieval_module, "guarded_execute", execute)
    documents = HybridRetriever(Settings(), None).whole_resume("skills")
    assert [doc["id"] for doc in documents] == list(range(1, count + 1))
    assert len(queries) == 1 and "ORDER BY (metadata->>'page')" in queries[0]
    assert "embedding" not in queries[0]  # no vector needed


def test_a_bigger_index_falls_back_to_keyword_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Result:
        def __init__(self, rows: list[tuple[Any, ...]]) -> None:
            self.rows = rows

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self.rows

    def execute(_connection: Any, sql: str, _params: Any) -> Result:
        if "websearch_to_tsquery" in sql:
            return Result([(7, "keyword hit", {"page": 2}, 0.5)])
        return Result(_rows(WHOLE_RESUME_MAX_CHUNKS + 1))

    monkeypatch.setattr(
        retrieval_module, "connect", lambda _u: _FakeConnection()
    )
    monkeypatch.setattr(retrieval_module, "guarded_execute", execute)
    retriever = HybridRetriever(Settings(), None)
    documents = retriever.whole_resume("GraphRAG")
    assert [doc["id"] for doc in documents] == [7]
    # Keyword results depend on the question, so they aren't cached.
    assert retrieval_module._whole_resume_chunks is None


def _search_tool(monkeypatch: pytest.MonkeyPatch, retriever: Any) -> Any:
    import app.agent as agent_module
    from app.agent import build_resume_agent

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
            tool_retry_attempts=3,
        ),
        retriever,
    )
    (search_tool,) = captured["tools"]
    return search_tool


def _call_tool(search_tool: Any, embeddings_down: bool) -> str:
    from langchain_core.messages import AIMessage
    from langgraph.graph import START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    from app.access_control import VISITOR
    from app.agent import ResumeAgentContext

    graph = StateGraph(MessagesState, context_schema=ResumeAgentContext)
    graph.add_node("tools", ToolNode([search_tool], handle_tool_errors=False))
    graph.add_edge(START, "tools")
    call = {"name": "search_resume", "args": {"query": "role"}, "id": "c1"}
    result = graph.compile().invoke(
        {"messages": [AIMessage(content="", tool_calls=[call])]},
        context=ResumeAgentContext(
            principal=VISITOR, embeddings_down=embeddings_down
        ),
    )
    return result["messages"][-1].content


class _Retriever:
    def __init__(self) -> None:
        self.searches = 0
        self.whole = 0

    def search(self, _query: str) -> list[dict[str, Any]]:
        self.searches += 1
        raise EmbeddingsUnavailable("down")

    def whole_resume(self, _query: str) -> list[dict[str, Any]]:
        self.whole += 1
        return CHUNKS


def _assert_all_chunks_cited_in_order(text: str) -> None:
    markers = [
        "[S1] [Resume page 1]",
        "[S2] [Resume page 1]",
        "[S3] [Resume page 2]",
        "[S4] [Resume page 2]",
    ]
    positions = [text.index(marker) for marker in markers]
    assert positions == sorted(positions)
    assert all(f"chunk {n}" in text for n in range(1, 5))


def test_tool_reads_the_whole_resume_at_once_when_embeddings_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retriever = _Retriever()
    text = _call_tool(_search_tool(monkeypatch, retriever), False)
    _assert_all_chunks_cited_in_order(text)
    # Not retried: one failed search, then straight to the whole resume.
    assert retriever.searches == 1 and retriever.whole == 1


def test_tool_skips_the_embedding_when_already_known_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retriever = _Retriever()
    text = _call_tool(_search_tool(monkeypatch, retriever), True)
    _assert_all_chunks_cited_in_order(text)
    assert retriever.searches == 0 and retriever.whole == 1


def test_database_failures_are_still_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Flaky(_Retriever):
        def search(self, _query: str) -> list[dict[str, Any]]:
            self.searches += 1
            if self.searches == 1:
                raise httpx.ConnectError("db blip")
            return CHUNKS[:1]

    retriever = Flaky()
    text = _call_tool(_search_tool(monkeypatch, retriever), False)
    assert "[S1] [Resume page 1]" in text
    assert retriever.searches == 2 and retriever.whole == 0


# --- backup chat models ---


def test_backup_models_are_sent_as_an_openrouter_model_list() -> None:
    from app.agent import model_fallback_routing

    settings = Settings(
        openrouter_model="main/model:free",
        openrouter_fallback_models=(
            " backup/one:free, main/model:free,backup/two:free,backup/one:free"
        ),
    )
    routing = model_fallback_routing(settings)
    # Main model first, then the backups in order, without repeats.
    assert routing == {
        "models": ["main/model:free", "backup/one:free", "backup/two:free"]
    }
    # No provider pin: it would bind the backups to that provider too.
    assert "provider" not in routing


def test_without_backups_the_main_model_stays_pinned() -> None:
    from app.agent import model_fallback_routing

    routing = model_fallback_routing(
        Settings(
            openrouter_fallback_models="",
            openrouter_provider_only="nvidia",
            openrouter_allow_fallbacks=False,
        )
    )
    assert routing == {
        "provider": {"only": ["nvidia"], "allow_fallbacks": False}
    }


def test_the_agent_sends_the_backup_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.agent as agent_module

    captured: dict = {}
    monkeypatch.setattr(
        agent_module,
        "create_agent",
        lambda **kwargs: captured.update(kwargs) or kwargs,
    )
    settings = Settings(
        openrouter_api_key_1="x",
        openrouter_key_usage_sync=False,
        openrouter_fallback_models="backup/one:free",
    )
    agent_module.build_resume_agent(settings, _Retriever())
    body = captured["model"].extra_body
    assert body["models"] == [settings.openrouter_model, "backup/one:free"]
    assert "provider" not in body


# --- circuit breaker ---


def test_a_failure_skips_the_embedding_service_for_a_while(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    class Down:
        def embed_query(self, _text: str) -> list[float]:
            calls["n"] += 1
            raise httpx.ReadTimeout("timed out after 60 s")

    clock = {"now": 1000.0}
    monkeypatch.setattr(
        retrieval_module.time, "monotonic", lambda: clock["now"]
    )
    assert main_module.query_vector_or_none(Down(), "role?") is None
    # Within the window: no call, no wait.
    assert main_module.query_vector_or_none(Down(), "skills?") is None
    with pytest.raises(EmbeddingsUnavailable):
        HybridRetriever(Settings(), Down()).search("GraphRAG")
    assert calls["n"] == 1
    # After the window: tried again.
    clock["now"] += retrieval_module.EMBEDDINGS_RETRY_AFTER_SECONDS + 1
    assert main_module.query_vector_or_none(Down(), "role?") is None
    assert calls["n"] == 2


def test_a_working_embedding_closes_the_breaker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 1000.0}
    monkeypatch.setattr(
        retrieval_module.time, "monotonic", lambda: clock["now"]
    )
    retrieval_module.mark_embeddings_down()
    assert retrieval_module.embeddings_known_down()
    clock["now"] += retrieval_module.EMBEDDINGS_RETRY_AFTER_SECONDS + 1

    class Up:
        def embed_query(self, _text: str) -> list[float]:
            return [0.1] * 2048

    assert main_module.query_vector_or_none(Up(), "role?") is not None
    clock["now"] -= retrieval_module.EMBEDDINGS_RETRY_AFTER_SECONDS
    assert not retrieval_module.embeddings_known_down()
