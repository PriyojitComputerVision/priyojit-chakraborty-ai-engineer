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
    state: dict[str, Any] = {
        "calls": 0,
        "headers": [],
        "queries": [],
        "runs": [_run()],
        "sessions": [{"id": SESSION, "tenant_id": TENANT}],
    }
    monkeypatch.setenv("LANGSMITH_API_KEY", KEY)
    monkeypatch.delenv("LANGSMITH_ENDPOINT", raising=False)
    monkeypatch.setattr(langsmith_view, "tracing_status", lambda: "on")
    monkeypatch.setattr(
        langsmith_view, "tracing_project", lambda: "resume-production"
    )
    monkeypatch.setattr(
        langsmith_view,
        "tracing_details",
        lambda: {
            "tracing_destination": "agent resume / production",
            "tracing_upload_errors": 0,
        },
    )

    def get(url, params=None, headers=None, timeout=None):
        state["calls"] += 1
        state["headers"].append(headers)
        assert (
            url == "https://api.smith.langchain.com/api/v2/sessions"
            and params["name"] == "resume-production"
        )
        return _Response(
            200, {"items": state["sessions"], "next_cursor": None}
        )

    def post(url, json=None, headers=None, timeout=None):
        state["calls"] += 1
        state["queries"].append(json)
        assert url == "https://api.smith.langchain.com/api/v2/runs/query"
        assert (
            json["project_ids"] == [SESSION]
            and json["is_root"]
            and json["min_start_time"]
        )
        return _Response(200, {"items": state["runs"], "next_cursor": None})

    monkeypatch.setattr(langsmith_view.requests, "get", get)
    monkeypatch.setattr(langsmith_view.requests, "post", post)
    langsmith_view.clear_cache()
    yield state
    langsmith_view.clear_cache()


def test_card_lists_runs_with_links_and_no_inputs_or_key(
    langsmith: dict[str, Any],
) -> None:
    html = admin_module._tracing_section()
    assert (
        "id='tracing'" in html
        and "data-refresh" in html
        and "table-scroll" in html
    )
    assert "resume-chat" in html and "3.5 s" in html and "1,234" in html
    assert (
        f"https://smith.langchain.com/o/{TENANT}/projects/p/{SESSION}" in html
    )
    assert "rel='noopener noreferrer'" in html
    assert "agent resume / production" in html and "resume-production" in html
    assert "SECRET" not in html and KEY not in html
    assert langsmith["headers"][0] == {
        "x-api-key": KEY
    }  # the key only goes to LangSmith


def test_runs_query_never_asks_for_inputs_or_outputs(
    langsmith: dict[str, Any],
) -> None:
    langsmith_view.tracing_overview()
    selects = langsmith["queries"][0]["selects"]
    assert "APP_PATH" in selects and not {
        "INPUTS",
        "OUTPUTS",
        "INPUTS_PREVIEW",
        "OUTPUTS_PREVIEW",
    } & set(selects)


def test_uppercase_v2_status_still_gets_its_badge(
    langsmith: dict[str, Any],
) -> None:
    langsmith["runs"] = [_run(status="SUCCESS")]
    assert "badge answered'>success<" in admin_module._tracing_section()


def test_brownout_410_shows_on_the_card(
    langsmith: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        langsmith_view.requests, "get", lambda *_a, **_k: _Response(410, {})
    )
    assert "LangSmith answered HTTP 410." in admin_module._tracing_section()


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://eu.api.smith.langchain.com",
        "https://eu.api.smith.langchain.com/",
        "https://eu.api.smith.langchain.com/api/v1",
        "https://eu.api.smith.langchain.com/api",
    ],
)
def test_api_base_accepts_every_endpoint_spelling(
    monkeypatch: pytest.MonkeyPatch, endpoint: str
) -> None:
    from app.tracing import api_base

    monkeypatch.setenv("LANGSMITH_ENDPOINT", endpoint)
    assert api_base() == "https://eu.api.smith.langchain.com"


def test_card_escapes_run_fields_and_drops_foreign_links(
    langsmith: dict[str, Any],
) -> None:
    langsmith["runs"] = [
        _run(
            name="<img src=x onerror=alert(1)>",
            app_path="https://evil.example/o/x",
        )
    ]
    html = admin_module._tracing_section()
    assert "<img" not in html and "&lt;img" in html
    assert "evil.example" not in html


def test_results_are_cached_between_auto_refreshes(
    langsmith: dict[str, Any],
) -> None:
    langsmith_view.tracing_overview()
    langsmith_view.tracing_overview()
    assert langsmith["calls"] == 2  # one sessions + one runs call, then cached
    langsmith_view.tracing_overview(force=True)
    assert langsmith["calls"] == 4


def test_langsmith_problems_show_on_the_card(
    langsmith: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    langsmith["sessions"] = []
    assert (
        "No project named resume-production yet"
        in admin_module._tracing_section()
    )

    langsmith_view.clear_cache()

    def down(*_args, **_kwargs):
        raise langsmith_view.requests.ConnectionError("boom")

    monkeypatch.setattr(langsmith_view.requests, "get", down)
    html = admin_module._tracing_section()
    assert "be reached just now" in html and "boom" not in html


def test_unconfigured_tracing_never_calls_langsmith(
    langsmith: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        langsmith_view, "tracing_status", lambda: "not configured"
    )
    html = admin_module._tracing_section()
    assert (
        "configured (no LANGSMITH_API_KEY" in html and langsmith["calls"] == 0
    )


def test_tracing_card_needs_its_own_admin_grant() -> None:
    assert "admin:view_tracing" in ADMIN_POLICIES
    assert not is_authorized(
        VISITOR, "admin:view_tracing", admin_module.ADMIN_RESOURCE
    )
