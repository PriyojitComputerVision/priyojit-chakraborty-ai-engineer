import os

# Keep tests offline and independent of the developer's .env: no tracing, no
# real OpenRouter keys, no key-usage lookups. Set before the app is imported.
os.environ["LANGSMITH_TRACING"] = "false"
for _name in (
    "OPENROUTER_API_KEY_1",
    "OPENROUTER_API_KEY_2",
    "OPENROUTER_API_KEY_3",
):
    os.environ[_name] = ""
os.environ["OPENROUTER_KEY_USAGE_SYNC"] = "false"
os.environ["SESSION_QUESTION_LIMIT"] = "10"
os.environ["OPENROUTER_REQUESTS_PER_QUESTION"] = "2"
os.environ["OPENROUTER_DAILY_MAX_CALLS"] = "150"
# TestClient's origin is the site origin; the chat WebSocket accepts only that.
os.environ["PUBLIC_BASE_URL"] = "http://testserver"
# TestClient speaks plain http and drops Secure cookies (production is
# https-only).
os.environ["SESSION_COOKIE_SECURE"] = "false"
# Like CI (which has no .env): never reach the developer's real object storage
# or database. Environment variables override .env; tests that need storage
# pass their own Settings and fake the client.
for _name in (
    "S3_BUCKET",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_ENDPOINT_URL_S3",
):
    os.environ[_name] = ""
os.environ["DATABASE_URL"] = "postgresql://127.0.0.1:1/unused"

# The real resume isn't in git (public repository): every test reads a
# generated sample with the same structure and no personal details.
import tempfile
from pathlib import Path

from scripts.sample_resume import write_sample_resume

_SAMPLE_DIR = Path(tempfile.mkdtemp(prefix="resume-tests-"))
os.environ["RESUME_PDF_PATH"] = str(
    write_sample_resume(_SAMPLE_DIR / "sample-resume.pdf")
)

import pytest

import app.main as main_module
from app.admin import reset_login_throttle
from app.key_pool import clear_key_pools


@pytest.fixture(autouse=True)
def fresh_key_pools() -> None:
    clear_key_pools()
    main_module._session_limits.clear()
    main_module._session_last_seen.clear()
    main_module._ended_sessions.clear()
    reset_login_throttle()


@pytest.fixture(autouse=True)
def embeddings_up() -> None:
    """No test inherits another's embedding outage or cached chunks."""
    from app import retrieval

    retrieval._embeddings_down_until = 0.0
    retrieval.clear_whole_resume_cache()


@pytest.fixture(autouse=True)
def assume_s3_delivery_is_healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests offline: the real check performs an S3 HeadObject request."""
    monkeypatch.setattr(
        main_module, "s3_delivery_available", lambda _settings: True
    )


@pytest.fixture(autouse=True)
def skip_index_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests offline: the real sync reads PostgreSQL and may re-ingest."""
    monkeypatch.setattr(
        main_module, "ensure_index_current", lambda _settings: "current"
    )


@pytest.fixture(autouse=True)
def skip_startup_maintenance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        main_module, "_startup_maintenance", lambda _settings: None
    )


@pytest.fixture(autouse=True)
def recorded_chat_turns(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Keep tests offline: capture chat transcripts instead of writing to
    PostgreSQL.
    """
    turns: list[dict] = []

    def record(
        database_url,
        session_digest,
        question,
        answer,
        outcome,
        sources,
        max_conversations,
    ):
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
        lambda settings: DailyUsage(
            limit=50, used=0, remaining=50, available=True
        ),
    )
