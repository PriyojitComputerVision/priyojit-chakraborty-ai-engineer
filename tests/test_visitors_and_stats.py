"""Tilly the visitor counter (PostgreSQL) and the admin's "Today at a glance"
card: today's LLM calls with a green / yellow / red light, behind their own
RBAC + ABAC grant."""

import time
from datetime import date
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

import app.admin as admin_module
import app.main as main_module
import app.visitors as visitors_module
from app.access_control import (
    LLM_USAGE_RESOURCE,
    VISITOR,
    Principal,
    is_authorized,
)
from app.settings import Settings
from app.sql_guard import check_sql
from app.usage import DailyUsage

BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"
DAY = date(2026, 12, 12)


def _admin(
    login_at: float | None = None, authenticated: str = "true"
) -> Principal:
    return Principal(
        subject="admin",
        roles=frozenset({"admin"}),
        attributes={
            "clearance": "internal",
            "purpose": "resume_maintenance",
            "authenticated": authenticated,
            "login_at": str(time.time() if login_at is None else login_at),
        },
    )


# --- visitor counter
# ------------------------------------------------------------------


def test_bots_and_scripts_are_not_counted() -> None:
    for agent in (
        "",
        "Googlebot/2.1",
        "curl/8.4",
        "python-requests/2.32",
        "HeadlessChrome/120",
        "UptimeRobot/2.0",
    ):
        assert visitors_module.is_bot(agent), agent
    assert not visitors_module.is_bot(BROWSER)


def test_a_browser_is_counted_once_a_day_and_only_as_a_digest() -> None:
    session: dict = {}
    digest = visitors_module.visit_to_record(session, BROWSER, DAY)
    assert digest and len(digest) == 32
    assert (
        session["visitor_id"] not in digest
    )  # the random ID itself is never stored
    assert (
        visitors_module.visit_to_record(session, BROWSER, DAY) is None
    )  # same day
    assert (
        visitors_module.visit_to_record(session, BROWSER, date(2026, 12, 13))
        == digest
    )  # same visitor
    assert visitors_module.visit_to_record({}, "Googlebot/2.1", DAY) is None


def test_visitor_sql_passes_the_guard() -> None:
    check_sql(
        "INSERT INTO site_visitors (visit_day, visitor_digest) VALUES (%s, "
        "%s) ON CONFLICT (visit_day, visitor_digest) DO NOTHING",
        "request",
    )
    check_sql(
        "SELECT count(DISTINCT visitor_digest), count(*) FILTER (WHERE "
        "visit_day = %s) FROM site_visitors",
        "request",
    )
    check_sql(
        "CREATE INDEX IF NOT EXISTS site_visitors_digest_idx ON "
        "site_visitors (visitor_digest)",
        "maintenance",
    )


def test_counting_started_on_12_dec_2026() -> None:
    assert visitors_module.VISITORS_SINCE == "2026-12-12"
    assert visitors_module.VISITORS_SINCE_LABEL == "12 Dec 2026"


def test_page_load_records_the_visit_once_per_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Counted when the page's script loads /api/session, never on "/" itself,
    # so the homepage leaves the session cookie alone (deploy cookie reset).
    recorded: list[tuple] = []
    monkeypatch.setattr(
        main_module, "record_visit", lambda *args: recorded.append(args)
    )
    browser = TestClient(main_module.app)
    assert browser.get("/", headers={"User-Agent": BROWSER}).status_code == 200
    assert not recorded
    assert (
        browser.get(
            "/api/session", headers={"User-Agent": BROWSER}
        ).status_code
        == 200
    )
    assert (
        browser.get(
            "/api/session", headers={"User-Agent": BROWSER}
        ).status_code
        == 200
    )
    bot = TestClient(main_module.app)
    assert (
        bot.get(
            "/api/session", headers={"User-Agent": "Googlebot/2.1"}
        ).status_code
        == 200
    )
    assert len(recorded) == 1  # once per browser per day; bots skipped


def test_visitor_api_reports_the_total_or_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main_module,
        "visitor_counts",
        lambda url, day: visitors_module.VisitorCounts(total=42, today=3),
    )
    with TestClient(main_module.app) as client:
        body = client.get(
            "/api/visitors", headers={"User-Agent": BROWSER}
        ).json()
    assert body == {
        "available": True,
        "total": 42,
        "since": "2026-12-12",
    }  # today's figure stays admin-only

    def broken(url: str, day: date) -> None:
        raise psycopg.OperationalError("down")

    monkeypatch.setattr(main_module, "visitor_counts", broken)
    with TestClient(main_module.app) as client:
        body = client.get(
            "/api/visitors", headers={"User-Agent": BROWSER}
        ).json()
    assert body["available"] is False and body["total"] is None


# --- calls traffic light and access
# ---------------------------------------------------


def test_call_level_is_green_yellow_red() -> None:
    assert admin_module.call_level(0, 150) == "green"
    assert admin_module.call_level(74, 150) == "green"
    assert admin_module.call_level(75, 150) == "yellow"  # 50%
    assert admin_module.call_level(119, 150) == "yellow"
    assert admin_module.call_level(120, 150) == "red"  # 80%
    assert admin_module.call_level(150, 150) == "stopped"
    assert admin_module.call_level(10, 150, available=False) == "stopped"


def test_llm_call_count_needs_its_own_admin_grant() -> None:
    assert is_authorized(_admin(), "admin:view_llm_usage", LLM_USAGE_RESOURCE)
    assert not is_authorized(
        VISITOR, "admin:view_llm_usage", LLM_USAGE_RESOURCE
    )  # RBAC
    assert not is_authorized(
        _admin(time.time() - 9 * 3600),
        "admin:view_llm_usage",
        LLM_USAGE_RESOURCE,
    )  # stale
    assert not is_authorized(
        _admin(authenticated="false"),
        "admin:view_llm_usage",
        LLM_USAGE_RESOURCE,
    )
    public_clearance = _admin().model_copy(
        update={"attributes": {**_admin().attributes, "clearance": "public"}}
    )
    assert not is_authorized(
        public_clearance, "admin:view_llm_usage", LLM_USAGE_RESOURCE
    )  # ABAC


def _stub_counts(monkeypatch: pytest.MonkeyPatch, used: int = 80) -> None:
    monkeypatch.setattr(
        admin_module,
        "daily_usage",
        lambda settings: DailyUsage(
            limit=150,
            used=used,
            remaining=150 - used,
            available=True,
            keys=3,
            resets_at_label="5:30 AM IST, 13 Dec",
        ),
    )
    monkeypatch.setattr(
        admin_module,
        "visitor_counts",
        lambda url, day, fresh=False: visitors_module.VisitorCounts(
            total=1234, today=17
        ),
    )
    from app.link_clicks import TARGET_LABELS, LinkCounts

    monkeypatch.setattr(
        admin_module,
        "link_counts",
        lambda url, day: {
            target: LinkCounts(0, 0, []) for target in TARGET_LABELS
        },
    )
    monkeypatch.setattr(
        admin_module,
        "visitor_locations",
        lambda url, day, limit=10: visitors_module.VisitorLocations([], 0, 0),
    )


def test_stats_card_shows_calls_light_and_visitors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_counts(monkeypatch, used=80)
    payload = admin_module.stats_payload(Settings(), _admin())
    assert (
        payload["calls"]["used"] == 80
        and payload["calls"]["level"] == "yellow"
    )
    assert payload["visitors"] == {
        "status": "ok",
        "total": 1234,
        "today": 17,
        "since": "12 Dec 2026",
    }
    html = admin_module._stats_section(Settings(), _admin())
    assert (
        "light yellow" in html
        and "80 / 150" in html
        and "LLM calls made today" in html
    )
    assert "1,234" in html and "counting since 12 Dec 2026" in html


def test_stats_without_the_usage_grant_hide_the_call_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_counts(monkeypatch)
    no_grant = _admin(authenticated="false")
    payload = admin_module.stats_payload(Settings(), no_grant)
    assert payload["calls"] is None and payload["visitors"]["total"] == 1234
    assert "LLM calls made today" not in admin_module._stats_html(payload)


def test_stats_endpoint_requires_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _stub_counts(monkeypatch, used=10)
    monkeypatch.setattr(admin_module, "_admin_enabled", lambda settings: True)
    client = TestClient(main_module.app)
    assert client.get("/admin/stats").status_code == 403
    monkeypatch.setattr(
        admin_module, "admin_principal", lambda request: _admin()
    )
    response = client.get("/admin/stats")
    assert (
        response.status_code == 200
        and response.headers["cache-control"] == "no-store"
    )
    assert response.json()["calls"]["level"] == "green"


def test_admin_js_updates_the_card_safely() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "static" / "admin.js"
    ).read_text(encoding="utf-8")
    block = source.split("// Today at a glance", 1)[1]
    assert "innerHTML" not in block and "textContent" in block
    assert "if (calls)" in block  # no call count without admin:view_llm_usage
