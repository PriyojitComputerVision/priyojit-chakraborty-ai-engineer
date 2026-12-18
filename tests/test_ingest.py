from itertools import pairwise
from typing import Any

import pytest

import app.ingest as ingest_module
from app.index_sync import CHUNK_OVERLAP, CHUNK_SIZE, CHUNKING
from app.ingest import read_resume_chunks
from app.settings import Settings


def test_resume_pdf_is_split_into_page_cited_chunks() -> None:
    chunks = read_resume_chunks(Settings().resume_pdf_path)

    assert chunks
    assert any(
        "priyojit chakraborty" in content.casefold() for content, _ in chunks
    )
    assert all(len(content) <= CHUNK_SIZE for content, _ in chunks)
    assert all("page" in metadata for _, metadata in chunks)
    overlaps = [
        int(left_metadata["start_index"])
        + len(left_content)
        - int(right_metadata["start_index"])
        for (left_content, left_metadata), (
            right_content,
            right_metadata,
        ) in pairwise(chunks)
        if left_metadata["page"] == right_metadata["page"]
    ]
    assert overlaps
    assert all(0 <= overlap <= CHUNK_OVERLAP for overlap in overlaps)
    assert all(metadata["chunking"] == CHUNKING for _, metadata in chunks)
    first_metadata = chunks[0][1]
    assert {
        "title",
        "author",
        "subject",
        "creator",
        "producer",
    } <= first_metadata.keys()
    assert {
        "source",
        "document_sha256",
        "page_count",
        "chunk_index",
    } <= first_metadata.keys()


def test_ingestion_uses_the_embedding_specific_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class FakeEmbeddings:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

        def embed_documents(self, _texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0]]

    monkeypatch.setattr(
        ingest_module,
        "read_resume_chunks",
        lambda _path: [("resume text", {"page": 1})],
    )
    monkeypatch.setattr(
        ingest_module, "upload_resume_pdf", lambda _settings: None
    )
    monkeypatch.setattr(ingest_module, "OpenRouterEmbeddings", FakeEmbeddings)
    monkeypatch.setattr(
        ingest_module, "initialize_database", lambda *_args: None
    )
    monkeypatch.setattr(
        ingest_module,
        "replace_resume_chunks",
        lambda _settings, chunks: len(chunks),
    )

    result = ingest_module.ingest_resume(
        Settings(
            openrouter_api_key_1="embedding-only-key",
            openrouter_key_usage_sync=False,
        )
    )

    assert result == 1
    assert captured["key_pool"].keys == ["embedding-only-key"]
