import random
import string
from typing import Any, Self

import pytest

from app.retrieval import (
    HybridRetriever,
    SemanticAnswerCache,
    reciprocal_rank_fusion,
    semantic_cache_hit,
)
from app.settings import Settings


def test_reciprocal_rank_fusion_combines_and_deduplicates_results() -> None:
    result = reciprocal_rank_fusion(
        [
            [{"id": 1, "content": "first"}, {"id": 2, "content": "second"}],
            [{"id": 2, "content": "second"}, {"id": 3, "content": "third"}],
        ]
    )

    assert [document["id"] for document in result] == [2, 1, 3]
    assert result[0]["score"] > result[1]["score"]


def test_semantic_cache_threshold_is_inclusive() -> None:
    assert semantic_cache_hit(0.96, 0.96)
    assert not semantic_cache_hit(0.959, 0.96)


def test_semantic_cache_uses_separate_table_and_expires_after_three_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.retrieval as retrieval_module

    connection = FakeConnection()
    monkeypatch.setattr(retrieval_module, "connect", lambda _url: connection)

    SemanticAnswerCache(Settings()).store(
        question="What skills are listed?",
        answer="Python [S1]",
        query_vector=[1.0, 0.0],
        sources=[{"id": "S1", "page": 1}],
    )

    assert len(connection.calls) == 2
    assert "DELETE FROM semantic_cache" in connection.calls[0][0]
    insert_sql, insert_params = connection.calls[1]
    assert "INSERT INTO semantic_cache" in insert_sql
    assert "resume_chunks" not in insert_sql
    assert insert_params[-1] == 72


class FakeCursor:
    def fetchall(self) -> list[tuple[Any, ...]]:
        return []


class FakeConnection:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(
        self,
        query: str,
        params: tuple[Any, ...] | None = None,
    ) -> FakeCursor:
        self.calls.append((query, params))
        return FakeCursor()


class FakeEmbeddings:
    def embed_query(self, _query: str) -> list[float]:
        return [0.0] * 384


INJECTION_CASES = [
    "' OR '1'='1",
    "'; DROP TABLE resume_chunks; --",
    "' UNION SELECT password FROM users --",
    "x'); SELECT pg_sleep(5); --",
    "Robert'); DROP TABLE students;--",
    "100%'; DELETE FROM semantic_cache; --",
    "x' /* comment */ OR 1=1 --",
]


def _random_query_inputs() -> list[str]:
    randomizer = random.Random(20261209)
    alphabet = string.ascii_letters + string.digits + "'\";-%_()/* "
    return [
        "FUZZ_INPUT_"
        + "".join(
            randomizer.choice(alphabet)
            for _ in range(randomizer.randint(1, 80))
        )
        for _ in range(100)
    ]


@pytest.mark.parametrize("query", INJECTION_CASES + _random_query_inputs())
def test_search_binds_untrusted_query_text_as_sql_parameters(
    monkeypatch: pytest.MonkeyPatch,
    query: str,
) -> None:
    import app.retrieval as retrieval_module

    connection = FakeConnection()
    monkeypatch.setattr(retrieval_module, "connect", lambda _url: connection)

    results = HybridRetriever(Settings(), FakeEmbeddings()).search(query)

    assert results == []
    assert len(connection.calls) == 2
    for sql, _params in connection.calls:
        assert query not in sql
    assert connection.calls[1][1] == (
        query,
        query,
        query,
        retrieval_module.TOP_K,
    )


def test_answer_cache_is_versioned_so_old_answers_are_never_served() -> None:
    import inspect

    from app.retrieval import ANSWER_CACHE_SCOPE, SemanticAnswerCache

    # v1 answers were cached while contact details were still redacted.
    assert ANSWER_CACHE_SCOPE != "resume_public"
    for method in (SemanticAnswerCache.lookup, SemanticAnswerCache.store):
        assert (
            inspect.signature(method).parameters["scope"].default
            == ANSWER_CACHE_SCOPE
        )
