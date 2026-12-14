"""The Admin agent (the manager in a suit) and Bruno the bouncer on the admin pages,
and the agent's place in the family: Priyojit, then the manager, then everyone else."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.admin as admin_module
import app.main as main_module
from app.admin import hash_password
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
AGENT_JS = (ROOT / "static" / "admin-agent.js").read_text(encoding="utf-8")
ADMIN_CSS = (ROOT / "static" / "admin.css").read_text(encoding="utf-8")
STYLES = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
HTML = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")


@pytest.fixture
def admin_client(monkeypatch: pytest.MonkeyPatch):
    configured = Settings(admin_username="owner@example.com", admin_password_hash=hash_password("s3cret-pass", 1000))
    main_module.app.dependency_overrides[admin_module._settings] = lambda: configured
    # The real dashboard needs the database; keep only the agent's part of it.
    monkeypatch.setattr(
        admin_module,
        "_dashboard",
        lambda request, settings, principal: admin_module._page(
            "Admin",
            admin_module._office(
                "desk",
                [("manager", admin_module.AGENT_WELCOME if request.session.pop("admin_welcome", False) else admin_module.AGENT_BACK)],
                welcome="Welcome back" in str(request.session),
            ),
        ),
    )
    try:
        yield TestClient(main_module.app)
    finally:
        main_module.app.dependency_overrides.clear()


def _csrf(page_text: str) -> str:
    return page_text.split("name='csrf' value='")[1].split("'")[0]


def test_sign_in_page_has_the_admin_agent_and_no_bouncer(admin_client: TestClient) -> None:
    page = admin_client.get("/admin").text
    assert "id='office'" in page and "data-scene='login'" in page
    assert "Admin agent · Manager" in page and "username and password, please" in page
    assert "office-line-bouncer" not in page
    assert "admin-agent.js" in page


def test_wrong_password_calls_the_bouncer_until_it_is_right(admin_client: TestClient) -> None:
    csrf = _csrf(admin_client.get("/admin").text)
    bad = admin_client.post("/admin/login", data={"username": "owner@example.com", "password": "nope", "csrf": csrf})
    assert "Incorrect username or password" in bad.text
    assert "office-line-bouncer" in bad.text and "Bruno · Security" in bad.text
    assert "Give me the correct username and password, or I&#x27;m not going anywhere" in bad.text
    again = admin_client.post("/admin/login", data={"username": "someone", "password": "nope", "csrf": csrf})
    assert "office-line-bouncer" in again.text  # he stays
    good = admin_client.post("/admin/login", data={"username": "owner@example.com", "password": "s3cret-pass", "csrf": csrf})
    assert good.status_code == 200
    assert "office-line-bouncer" not in good.text  # gone once it's right
    assert "Welcome back, sir!" in good.text and "data-scene='desk'" in good.text


def test_too_many_failures_keep_the_bouncer_at_the_door(admin_client: TestClient) -> None:
    csrf = _csrf(admin_client.get("/admin").text)
    for _ in range(admin_module.MAX_LOGIN_FAILURES):
        admin_client.post("/admin/login", data={"username": "x", "password": "y", "csrf": csrf})
    blocked = admin_client.post("/admin/login", data={"username": "x", "password": "y", "csrf": csrf})
    assert "too many wrong tries" in blocked.text and "office-line-bouncer" in blocked.text


def test_dropping_the_cookie_does_not_reset_the_login_limit(admin_client: TestClient) -> None:
    """A script that starts a new session for every guess is still stopped."""
    for _ in range(admin_module.MAX_LOGIN_FAILURES_PER_CLIENT):
        admin_client.cookies.clear()
        csrf = _csrf(admin_client.get("/admin").text)
        wrong = {"username": "x", "password": "y", "csrf": csrf}
        assert admin_client.post("/admin/login", data=wrong, headers={"Accept": "application/json"}).status_code == 401
    admin_client.cookies.clear()
    csrf = _csrf(admin_client.get("/admin").text)
    data = {"username": "owner@example.com", "password": "s3cret-pass", "csrf": csrf}
    paused = admin_client.post("/admin/login", data=data, headers={"Accept": "application/json"})
    assert paused.status_code == 429  # even the right password waits out the window
    assert paused.json() == {"ok": False, "error": admin_module.LOGIN_PAUSED_MESSAGE, "paused": True}
    page = admin_client.post("/admin/login", data=data)
    assert "stays shut for everyone for 15 minutes" in page.text


def test_overall_cap_holds_across_client_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    for index in range(admin_module.MAX_LOGIN_FAILURES_OVERALL):
        admin_module._record_login_failure(f"10.0.0.{index}", now)  # one try each, spoofed or not
    assert admin_module._login_throttled("10.9.9.9", now)
    assert not admin_module._login_throttled("10.9.9.9", now + admin_module.LOGIN_WINDOW_SECONDS)


def test_the_paused_bouncer_line_matches_the_popup() -> None:
    assert admin_module.BRUNO_PAUSED in SCRIPT and "result.paused === true" in SCRIPT


def test_the_welcome_is_shown_once_per_sign_in(admin_client: TestClient) -> None:
    csrf = _csrf(admin_client.get("/admin").text)
    first = admin_client.post("/admin/login", data={"username": "owner@example.com", "password": "s3cret-pass", "csrf": csrf})
    assert "Welcome back, sir!" in first.text
    again = admin_client.get("/admin").text
    assert "Welcome back, sir!" not in again and "Admin agent at the desk" in again


def test_popup_sign_in_json_has_no_agent_text_for_strangers(admin_client: TestClient) -> None:
    # The popup asks for JSON: errors carry no data, only the message.
    csrf = admin_client.get(
        "/admin/session", headers={"Accept": "application/json", "Sec-Fetch-Site": "same-origin"}
    ).json()["csrf"]
    bad = admin_client.post(
        "/admin/login",
        data={"username": "x", "password": "y", "csrf": csrf},
        headers={"Accept": "application/json"},
    )
    assert bad.status_code == 401 and set(bad.json()) == {"ok", "error"}


def test_office_markup_escapes_text() -> None:
    html = admin_module._office("desk", [("manager", "<script>alert(1)</script>")])
    assert "<script>alert" not in html and "&lt;script&gt;" in html


def test_admin_agent_script_acts_out_each_action_safely() -> None:
    assert "innerHTML" not in AGENT_JS and "insertAdjacentHTML" not in AGENT_JS
    for act in ("welcome", "desk", "notes", "mail", "filing", "approve", "reject", "pin", "scan", "goodbye"):
        assert f'"{act}"' in AGENT_JS, act
        assert f".act-{act}" in ADMIN_CSS, act
    # The latest 60 conversations come from his notes on the live chat log.
    assert "latest 60 conversations" in AGENT_JS
    # Each form gets its own act before it is sent.
    for action in ('"/admin/resume"', "/approve$/", "/reject$/", '"/admin/certificates/extract"', '"/admin/certificates"', '"/admin/logout"'):
        assert action in AGENT_JS, action
    # Welcome back: a banner and confetti, which reduced motion leaves still.
    assert '"🎉 Welcome back, sir! 🎉"' in AGENT_JS and ".welcome-banner" in ADMIN_CSS and ".confetti-piece" in ADMIN_CSS
    assert "prefers-reduced-motion" in AGENT_JS and "prefers-reduced-motion" in ADMIN_CSS
    # Small screens: the desk docks along the bottom and can be minimised.
    assert ".office-desk { right: 8px; left: 8px;" in ADMIN_CSS and "is-minimised" in AGENT_JS


def test_homepage_popup_has_the_agent_the_bouncer_and_the_welcome() -> None:
    assert 'id="admin-login-agents"' in HTML
    popup = SCRIPT[SCRIPT.index("// Admin sign-in popup.") : SCRIPT.index("// Auto-update:")]
    assert 'loginAgent("manager", AGENT_ASKS)' in popup
    assert "response.status === 401 || response.status === 429) callBouncer(" in popup
    assert "Give me the correct username and password, or I'm not going anywhere." in popup
    assert '"🎉 Welcome back, sir! 🎉"' in popup and "welcomeAdmin();" in popup
    assert ".login-welcome-banner" in STYLES and ".login-agent-bouncer" in STYLES


def test_the_manager_sits_between_priyojit_and_the_rest_of_the_family() -> None:
    family = SCRIPT[SCRIPT.index("function agentFamily()") : SCRIPT.index("function familyVoice")]
    assert 'id: "manager", kind: "manager", name: "Admin agent", role: "Manager"' in family
    ids = re.findall(r'\bid: "([a-z]+)"', family)
    assert ids[:3] == ["head", "manager", "cop"]
    assert 'kind === "manager"' in SCRIPT and '"manager-tie"' in SCRIPT
    # Each on a row of their own, the rest below them.
    assert ".family-member.family-head, .family-member.family-manager { grid-column: 1 / -1;" in STYLES
