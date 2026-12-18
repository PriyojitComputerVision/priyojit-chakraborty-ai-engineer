from typing import Any

import pytest

import app.embeddings as embedding_module
from app.embeddings import OpenRouterEmbeddings, _normalize_vector


class FakeResponse:
    def __init__(
        self,
        data: list[dict[str, Any]],
        status_code: int = 200,
    ) -> None:
        self.data = data
        self.status_code = status_code

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {"data": self.data}


def test_small_batch_uses_openrouter_and_normalizes_2048d_vectors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = [1.0] + [0.0] * 2047
    second = [0.0, 3.0] + [0.0] * 2046
    response = FakeResponse(
        [
            {"index": 1, "embedding": second},
            {"index": 0, "embedding": first},
        ]
    )
    captured: dict[str, Any] = {}

    def fake_post(**kwargs: Any) -> FakeResponse:
        captured.update(kwargs)
        return response

    monkeypatch.setattr(embedding_module.requests, "post", fake_post)
    client = OpenRouterEmbeddings(
        api_key="test-key",
        model="nvidia/nemotron-3.5-embed-1b:free",
        site_url="https://portfolio.example",
        site_name="Resume",
    )

    vectors = client.embed_documents(["resume skills", "work experience"])

    assert len(vectors) == 2
    assert len(vectors[0]) == 2048
    assert vectors[0][0] == pytest.approx(1.0)
    assert vectors[1][1] == pytest.approx(1.0)
    assert captured["url"] == "https://openrouter.ai/api/v1/embeddings"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["input"] == ["resume skills", "work experience"]


def test_embedding_request_rejects_wrong_dimension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        embedding_module.requests,
        "post",
        lambda **_kwargs: FakeResponse(
            [{"index": 0, "embedding": [1.0, 0.0]}]
        ),
    )
    client = OpenRouterEmbeddings(
        api_key="test-key",
        model="test-model",
        site_url="https://portfolio.example",
        site_name="Resume",
        dimension=2048,
    )

    with pytest.raises(ValueError, match="2048-dimensional"):
        client.embed_query("small local smoke test")


def test_embedding_request_retries_transient_server_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses = iter(
        [
            FakeResponse([], status_code=503),
            FakeResponse([{"index": 0, "embedding": [1.0] + [0.0] * 2047}]),
        ]
    )
    attempts = 0

    def fake_post(**_kwargs: Any) -> FakeResponse:
        nonlocal attempts
        attempts += 1
        return next(responses)

    monkeypatch.setattr(embedding_module.requests, "post", fake_post)
    monkeypatch.setattr(embedding_module, "sleep", lambda _seconds: None)
    client = OpenRouterEmbeddings(
        api_key="test-key",
        model="test-model",
        site_url="https://portfolio.example",
        site_name="Resume",
        max_retries=1,
    )

    vectors = client.embed_query("small retry test")

    assert attempts == 2
    assert len(vectors) == 2048


def test_embedding_response_is_pydantic_validated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        embedding_module.requests,
        "post",
        lambda **_kwargs: FakeResponse([{"index": 0, "embedding": ["NaN"]}]),
    )
    client = OpenRouterEmbeddings(
        api_key="test-key",
        model="test-model",
        site_url="https://portfolio.example",
        site_name="Resume",
    )

    with pytest.raises(ValueError, match="malformed embeddings response"):
        client.embed_query("validate embedding response")


def test_vector_normalization_and_invalid_vectors() -> None:
    assert _normalize_vector([3.0, 4.0]) == pytest.approx([0.6, 0.8])
    for vector in ([], [0.0, 0.0], [[1.0], [2.0]]):
        with pytest.raises(ValueError):
            _normalize_vector(vector)
