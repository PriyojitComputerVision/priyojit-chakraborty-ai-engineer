"""LangSmith on the deployed site.

The live site traced nothing because LANGSMITH_PROJECT was set beside
LANGSMITH_AGENT_ID / LANGSMITH_AGENT_ENVIRONMENT: the client then refuses to
pick a destination (EnvAddressError). These tests pin the fix: the agent
address wins, values are cleaned, and /api/health shows the client's own view.
"""

import logging
import os

import pytest

from app import tracing

NAMES = (
    "LANGSMITH_TRACING",
    "LANGSMITH_API_KEY",
    "LANGSMITH_ENDPOINT",
    "LANGSMITH_PROJECT",
    "LANGCHAIN_PROJECT",
    "LANGSMITH_AGENT_ID",
    "LANGSMITH_AGENT_ENVIRONMENT",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    yield monkeypatch
    for name in NAMES:
        os.environ.pop(name, None)
    tracing.reset_tracing_state()


def _render_env(env: pytest.MonkeyPatch, **extra: str) -> None:
    env.setenv("LANGSMITH_TRACING", "true")
    env.setenv("LANGSMITH_API_KEY", "lsv2_pt_example_key")
    env.setenv("LANGSMITH_AGENT_ID", "resume")
    env.setenv("LANGSMITH_AGENT_ENVIRONMENT", "production")
    for name, value in extra.items():
        env.setenv(name, value)


def test_project_beside_the_agent_address_is_dropped(clean_env) -> None:
    """The exact Render setup that traced nothing."""
    from langsmith import address as ls_address

    _render_env(clean_env, LANGSMITH_PROJECT="priyojit-resume")
    assert tracing.resolve_destination() == "address"
    assert "LANGSMITH_PROJECT" not in os.environ
    tracing._clear_langsmith_cache()
    address = (
        ls_address.address_from_env()
    )  # raises EnvAddressError on a conflict
    assert address is not None
    from langsmith import utils as langsmith_utils

    assert (
        langsmith_utils.get_tracer_project(return_default_value=False) is None
    )


def test_the_app_never_sets_a_project_itself(clean_env, tmp_path) -> None:
    _render_env(clean_env)
    tracing.export_tracing_environment(tmp_path / "missing.env")
    assert "LANGSMITH_PROJECT" not in os.environ
    assert tracing.tracing_project() == "resume-production"


def test_without_an_address_the_project_is_used(clean_env) -> None:
    clean_env.setenv("LANGSMITH_TRACING", "true")
    clean_env.setenv("LANGSMITH_API_KEY", "lsv2_pt_example_key")
    clean_env.setenv("LANGSMITH_PROJECT", "my-project")
    assert tracing.resolve_destination() == "project"
    assert tracing.tracing_project() == "my-project"


def test_dashboard_values_with_spaces_and_quotes_are_cleaned(
    clean_env,
) -> None:
    clean_env.setenv("LANGSMITH_TRACING", " true\n")
    clean_env.setenv("LANGSMITH_API_KEY", ' "lsv2_pt_example_key" ')
    clean_env.setenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com/ ")
    clean_env.setenv("LANGSMITH_AGENT_ID", "'resume'")
    clean_env.setenv("LANGSMITH_AGENT_ENVIRONMENT", "production ")
    tracing.normalize_tracing_environment()
    assert os.environ["LANGSMITH_TRACING"] == "true"
    assert os.environ["LANGSMITH_API_KEY"] == "lsv2_pt_example_key"
    assert (
        os.environ["LANGSMITH_ENDPOINT"] == "https://api.smith.langchain.com"
    )
    assert os.environ["LANGSMITH_AGENT_ID"] == "resume"
    assert tracing.tracing_project() == "resume-production"


def test_upload_failures_are_counted_with_a_short_reason_only() -> None:
    handler = tracing._UploadErrors()
    logger = logging.getLogger("test.langsmith.uploads")
    logger.addHandler(handler)
    logger.propagate = False
    logger.error(
        "LangSmith tracing error: Failed to submit trace data.\n 403 Client "
        "Error: Forbidden, key lsv2_pt_secret"
    )
    assert handler.last == "HTTP 403"
    logger.error("LangSmith tracing error: ConnectionError while connecting")
    assert handler.count == 2 and handler.last == "connection error"
    assert "lsv2" not in handler.last


def test_health_reports_the_client_view_but_never_the_key(clean_env) -> None:
    from fastapi.testclient import TestClient

    import app.main as main_module

    _render_env(
        clean_env,
        LANGSMITH_API_KEY="lsv2_pt_secret_value",
        LANGSMITH_PROJECT="priyojit-resume",
    )
    tracing.normalize_tracing_environment()
    body = TestClient(main_module.app).get("/api/health").json()
    assert body["tracing_client"] == "on"
    assert body["tracing_destination"] == "agent resume / production"
    assert body["tracing_project"] == "resume-production"
    assert "tracing_upload_errors" in body
    assert "lsv2" not in str(body)
