"""The admin panel's LangSmith card: no network, no key leakage, safe HTML."""

from typing import Any

import pytest

import app.admin as admin_module
from app import langsmith_view
from app.access_control import ADMIN_POLICIES, VISITOR, is_authorized

KEY = "lsv2_pt_secret_key_never_shown"
TENANT = "aaf44040-7ead-42bf-ad35-5598322c340e"
SESSION = "01a26494-a2c8-7ecc-af6d-53cd913257c1"


class _Response:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        return self._body


def _run(**overrides: Any) -> dict[str, Any]:
    run = {
        "name": "resume-chat",
        "status": "success",
        "start_time": "2026-12-12T18:14:32.320043",
        "end_time": "2026-12-12T18:14:35.820043",
        "total_tokens": 1234,
        "error": None,
        "app_path": f"/o/{TENANT}/projects/p/{SESSION}/r/abc?trace_id=abc",
        "inputs": {"question": "SECRET VISITOR QUESTION"},
        "outputs": {"answer": "SECRET ANSWER"},
    }
    run.update(overrides)
    return run


@pytest.fixture
def langsmith(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A fake LangSmith API; records the calls."""
    state: dict[str, Any] = {"calls": 0, "headers": [], "runs": [_run()], "sessions": [{"id": SESSION, "tenant_id": TENANT}]}
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    monkeypatch.setattr(langsmith_view, "tracing_status", lambda: "on")
    monkeypatch.setattr(langsmith_view, "tracing_project", lambda: "resume-production")
    monkeypatch.setattr(
        langsmith_view,
        "tracing_details",
        lambda: {"tracing_destination": "agent resume / production", "tracing_upload_errors": 0},
    )

    def get(url, params=None, headers=None, timeout=None):
        state["calls"] += 1
        state["headers"].append(headers)
        assert url.endswith("/api/v1/sessions") and params["name"] == "resume-production"
        return _Response(200, state["sessions"])

    def post(url, json=None, headers=None, timeout=None):
        state["calls"] += 1
        assert url.endswith("/api/v1/runs/query") and json["session"] == [SESSION] and json["is_root"]
        return _Response(200, {"runs": state["runs"]})

    monkeypatch.setattr(langsmith_view.requests, "get", get)
    monkeypatch.setattr(langsmith_view.requests, "post", post)
    langsmith_view.clear_cache()
    yield state
    langsmith_view.clear_cache()


def test_card_lists_runs_with_links_and_no_inputs_or_key(langsmith: dict[str, Any]) -> None:
    html = admin_module._tracing_section()
    assert "id='tracing'" in html and "data-refresh" in html and "table-scroll" in html
    assert "resume-chat" in html and "3.5 s" in html and "1,234" in html
    assert f"https://smith.langchain.com/o/{TENANT}/projects/p/{SESSION}" in html
    assert "rel='noopener noreferrer'" in html
    assert "agent resume / production" in html and "resume-production" in html
    assert "SECRET" not in html and KEY not in html
    assert langsmith["headers"][0] == {"x-api-key": KEY}  # the key only goes to LangSmith


def test_card_escapes_run_fields_and_drops_foreign_links(langsmith: dict[str, Any]) -> None:
    langsmith["runs"] = [_run(name="<img src=x onerror=alert(1)>", app_path="https://evil.example/o/x")]
    html = admin_module._tracing_section()
    assert "<img" not in html and "&lt;img" in html
    assert "evil.example" not in html


def test_results_are_cached_between_auto_refreshes(langsmith: dict[str, Any]) -> None:
    langsmith_view.tracing_overview()
    langsmith_view.tracing_overview()
    assert langsmith["calls"] == 2  # one sessions + one runs call, then cached
    langsmith_view.tracing_overview(force=True)
    assert langsmith["calls"] == 4


def test_langsmith_problems_show_on_the_card(langsmith: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    langsmith["sessions"] = []
    assert "No project named resume-production yet" in admin_module._tracing_section()

    langsmith_view.clear_cache()

    def down(*_args, **_kwargs):
        raise langsmith_view.requests.ConnectionError("boom")

    monkeypatch.setattr(langsmith_view.requests, "get", down)
    html = admin_module._tracing_section()
    assert "be reached just now" in html and "boom" not in html


def test_unconfigured_tracing_never_calls_langsmith(langsmith: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(langsmith_view, "tracing_status", lambda: "not configured")
    html = admin_module._tracing_section()
    assert "configured (no LANGSMITH_API_KEY" in html and langsmith["calls"] == 0


def test_tracing_card_needs_its_own_admin_grant() -> None:
    assert "admin:view_tracing" in ADMIN_POLICIES
    assert not is_authorized(VISITOR, "admin:view_tracing", admin_module.ADMIN_RESOURCE)
