import pytest

import app.main as main_module


@pytest.fixture(autouse=True)
def assume_s3_delivery_is_healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests offline: the real check performs an S3 HeadObject request."""
    monkeypatch.setattr(main_module, "s3_delivery_available", lambda _settings: True)


@pytest.fixture(autouse=True)
def skip_index_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests offline: the real sync reads PostgreSQL and may re-ingest."""
    monkeypatch.setattr(main_module, "ensure_index_current", lambda _settings: "current")


@pytest.fixture(autouse=True)
def skip_startup_maintenance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "_startup_maintenance", lambda _settings: None)


@pytest.fixture(autouse=True)
def recorded_chat_turns(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Keep tests offline: capture chat transcripts instead of writing to PostgreSQL."""
    turns: list[dict] = []

    def record(database_url, session_digest, question, answer, outcome, sources, max_conversations):
        turns.append(
            {
                "session_digest": session_digest,
                "question": question,
                "answer": answer,
                "outcome": outcome,
                "sources": sources,
                "max_conversations": max_conversations,
            }
        )

    monkeypatch.setattr(main_module, "record_chat_turn", record)
    return turns


@pytest.fixture(autouse=True)
def daily_budget_available(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.usage import DailyUsage, reset_provider_exhausted

    reset_provider_exhausted()
    monkeypatch.setattr(
        main_module,
        "daily_usage",
        lambda settings: DailyUsage(limit=50, used=0, remaining=50, available=True),
    )
