from pathlib import Path
from typing import Any

import pytest

import app.ingest as ingest_module
from app import index_sync
from app.index_sync import CHUNKING, IndexStatus
from app.settings import Settings


def _settings(tmp_path: Path, content: bytes) -> Settings:
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(content)
    return Settings(resume_pdf_path=pdf, auto_reindex=True)


def test_index_status_requires_matching_hash_and_chunks() -> None:
    assert IndexStatus("a", frozenset({"a"}), 3).is_current
    assert not IndexStatus("a", frozenset({"b"}), 3).is_current
    assert not IndexStatus("a", frozenset({"a", "b"}), 3).is_current
    assert not IndexStatus("a", frozenset(), 0).is_current


def test_index_status_requires_the_current_chunking() -> None:
    # Chunks from another chunk size, or from before chunking was stored, re-index.
    assert not IndexStatus("a", frozenset({"a"}), 3, frozenset({"2000/500"})).is_current
    assert not IndexStatus("a", frozenset({"a"}), 3, frozenset({""})).is_current
    assert IndexStatus("a", frozenset({"a"}), 3, frozenset({CHUNKING})).is_current


def test_changed_pdf_triggers_reingestion_and_unchanged_pdf_does_not(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    index_sync.reset_index_sync_cache()
    settings = _settings(tmp_path, b"%PDF-new")
    indexed: dict[str, Any] = {"sha": "old-hash", "ingests": 0}

    def fake_status(current: Settings) -> IndexStatus:
        return IndexStatus(
            index_sync.pdf_sha256(current.resume_pdf_path),
            frozenset({indexed["sha"]}),
            4,
        )

    def fake_ingest(current: Settings, upload: bool = True) -> int:
        indexed["ingests"] += 1
        indexed["sha"] = index_sync.pdf_sha256(current.resume_pdf_path)
        return 4

    monkeypatch.setattr(index_sync, "read_index_status", fake_status)
    monkeypatch.setattr(ingest_module, "ingest_resume", fake_ingest)

    assert index_sync.ensure_index_current(settings) == "reindexed"
    assert index_sync.ensure_index_current(settings) == "current"
    assert indexed["ingests"] == 1

    settings.resume_pdf_path.write_bytes(b"%PDF-edited-resume")
    assert index_sync.ensure_index_current(settings) == "reindexed"
    assert indexed["ingests"] == 2
    index_sync.reset_index_sync_cache()


def test_auto_reindex_can_be_disabled(tmp_path: Path) -> None:
    settings = _settings(tmp_path, b"%PDF")
    settings.auto_reindex = False
    assert index_sync.ensure_index_current(settings) == "skipped"
