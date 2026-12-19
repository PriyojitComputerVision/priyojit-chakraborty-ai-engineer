"""The Admin agent (the manager in a suit) and Bruno the bouncer on the admin
pages, and the agent's place in the family: Priyojit, then the manager, then
everyone else."""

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
    configured = Settings(
        admin_username="owner@example.com",
        admin_password_hash=hash_password("s3cret-pass", 1000),
    )
    main_module.app.dependency_overrides[admin_module._settings] = lambda: (
        configured
    )
    # The real dashboard needs the database; keep only the agent's part of it.
    monkeypatch.setattr(
        admin_module,
        "_dashboard",
        lambda request, settings, principal: admin_module._page(
            "Admin",
            admin_module._office(
                "desk",
                [
                    (
                        "manager",
                        admin_module.AGENT_WELCOME
                        if request.session.pop("admin_welcome", False)
                        else admin_module.AGENT_BACK,
                    )
                ],
                welcome="Welcome back" in str(request.session),
            ),
        ),
    )
    try:
        yield TestClient(main_module.app)
    finally:
        main_module.app.dependency_overrides.clear()


POPUP = {"Accept": "application/json", "Sec-Fetch-Site": "same-origin"}
JSON = {"Accept": "application/json"}


def _csrf(client: TestClient) -> str:
    """The sign-in token, as the home page's popup gets it."""
    return client.get("/admin/session", headers=POPUP).json()["csrf"]


def _login(client: TestClient, username: str, password: str, csrf: str):
    return client.post(
        "/admin/login",
        data={"username": username, "password": password, "csrf": csrf},
        headers=JSON,
    )


def test_admin_opened_directly_is_not_allowed(
    admin_client: TestClient,
) -> None:
    page = admin_client.get("/admin", headers={"Accept": "text/html"})
    assert page.status_code == 403
    assert (
        "Not allowed: 403" in page.text
        and "Are you lost?" in page.text
        and "open it directly" in page.text
    )
    assert (
        "password" not in page.text.lower() and "<form" not in page.text
    )  # no sign-in form
    assert "href='/'" in page.text  # the way back


def test_a_plain_form_sign_in_is_not_allowed(admin_client: TestClient) -> None:
    csrf = _csrf(admin_client)
    data = {
        "username": "owner@example.com",
        "password": "s3cret-pass",
        "csrf": csrf,
    }
    page = admin_client.post(
        "/admin/login", data=data
    )  # no JSON: not the popup
    assert page.status_code == 403 and "Not allowed" in page.text
    assert "admin_subject" not in str(admin_client.cookies)  # not signed in
    assert admin_client.get("/admin").status_code == 403


def test_sign_in_needs_the_popup_token(admin_client: TestClient) -> None:
    admin_client.get("/admin/session", headers=POPUP)
    assert (
        _login(
            admin_client, "owner@example.com", "s3cret-pass", "forged-token"
        ).status_code
        == 403
    )


def test_wrong_password_is_refused_until_it_is_right(
    admin_client: TestClient,
) -> None:
    csrf = _csrf(admin_client)
    bad = _login(admin_client, "owner@example.com", "nope", csrf)
    assert bad.status_code == 401 and bad.json() == {
        "ok": False,
        "error": admin_module.INCORRECT_LOGIN_MESSAGE,
    }
    assert admin_client.get("/admin").status_code == 403  # still not signed in
    good = _login(admin_client, "owner@example.com", "s3cret-pass", csrf)
    assert good.status_code == 200 and good.json() == {
        "ok": True,
        "redirect": "/admin",
    }
    page = admin_client.get("/admin")
    assert page.status_code == 200
    assert (
        "Welcome back, sir!" in page.text and "data-scene='desk'" in page.text
    )


def test_too_many_failures_keep_the_door_shut(
    admin_client: TestClient,
) -> None:
    csrf = _csrf(admin_client)
    for _ in range(admin_module.MAX_LOGIN_FAILURES):
        _login(admin_client, "x", "y", csrf)
    blocked = _login(admin_client, "owner@example.com", "s3cret-pass", csrf)
    assert blocked.status_code == 429
    assert blocked.json()["error"] == admin_module.TOO_MANY_FAILURES_MESSAGE


def test_dropping_the_cookie_does_not_reset_the_login_limit(
    admin_client: TestClient,
) -> None:
    """A script that starts a new session for every guess is still stopped."""
    for _ in range(admin_module.MAX_LOGIN_FAILURES_PER_CLIENT):
        admin_client.cookies.clear()
        assert (
            _login(admin_client, "x", "y", _csrf(admin_client)).status_code
            == 401
        )
    admin_client.cookies.clear()
    paused = _login(
        admin_client, "owner@example.com", "s3cret-pass", _csrf(admin_client)
    )
    assert (
        paused.status_code == 429
    )  # even the right password waits out the window
    assert paused.json() == {
        "ok": False,
        "error": admin_module.LOGIN_PAUSED_MESSAGE,
        "paused": True,
    }


def test_overall_cap_holds_across_client_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 1000.0
    for index in range(admin_module.MAX_LOGIN_FAILURES_OVERALL):
        admin_module._record_login_failure(
            f"10.0.0.{index}", now
        )  # one try each, spoofed or not
    assert admin_module._login_throttled("10.9.9.9", now)
    assert not admin_module._login_throttled(
        "10.9.9.9", now + admin_module.LOGIN_WINDOW_SECONDS
    )


def test_the_popup_bouncer_knows_about_the_pause() -> None:
    assert (
        "for everyone for 15 minutes" in SCRIPT
        and "result.paused === true" in SCRIPT
    )


def test_the_welcome_is_shown_once_per_sign_in(
    admin_client: TestClient,
) -> None:
    _login(
        admin_client, "owner@example.com", "s3cret-pass", _csrf(admin_client)
    )
    assert "Welcome back, sir!" in admin_client.get("/admin").text
    again = admin_client.get("/admin").text
    assert (
        "Welcome back, sir!" not in again
        and "Admin agent at the desk" in again
    )


def test_popup_sign_in_json_has_no_agent_text_for_strangers(
    admin_client: TestClient,
) -> None:
    # The popup asks for JSON: errors carry no data, only the message.
    csrf = admin_client.get(
        "/admin/session",
        headers={
            "Accept": "application/json",
            "Sec-Fetch-Site": "same-origin",
        },
    ).json()["csrf"]
    bad = admin_client.post(
        "/admin/login",
        data={"username": "x", "password": "y", "csrf": csrf},
        headers={"Accept": "application/json"},
    )
    assert bad.status_code == 401 and set(bad.json()) == {"ok", "error"}


def test_office_markup_escapes_text() -> None:
    html = admin_module._office(
        "desk", [("manager", "<script>alert(1)</script>")]
    )
    assert "<script>alert" not in html and "&lt;script&gt;" in html


def test_admin_agent_script_acts_out_each_action_safely() -> None:
    assert "innerHTML" not in AGENT_JS and "insertAdjacentHTML" not in AGENT_JS
    for act in (
        "welcome",
        "desk",
        "notes",
        "mail",
        "filing",
        "approve",
        "reject",
        "pin",
        "scan",
        "goodbye",
    ):
        assert f'"{act}"' in AGENT_JS, act
        assert f".act-{act}" in ADMIN_CSS, act
    # The latest 60 conversations come from his notes on the live chat log.
    assert "latest 60 conversations" in AGENT_JS
    # Each form gets its own act before it is sent.
    for action in (
        '"/admin/resume"',
        "/approve$/",
        "/reject$/",
        '"/admin/certificates/extract"',
        '"/admin/certificates"',
        '"/admin/logout"',
    ):
        assert action in AGENT_JS, action
    # Welcome back: a banner and confetti, which reduced motion leaves still.
    assert (
        '"🎉 Welcome back, sir! 🎉"' in AGENT_JS
        and ".welcome-banner" in ADMIN_CSS
        and ".confetti-piece" in ADMIN_CSS
    )
    assert (
        "prefers-reduced-motion" in AGENT_JS
        and "prefers-reduced-motion" in ADMIN_CSS
    )
    # Small screens: the desk docks along the bottom and can be minimised.
    assert (
        ".office-desk { right: 8px; left: 8px;" in ADMIN_CSS
        and "is-minimised" in AGENT_JS
    )


def test_homepage_popup_has_the_agent_the_bouncer_and_the_welcome() -> None:
    assert 'id="admin-login-agents"' in HTML
    popup = SCRIPT[
        SCRIPT.index("// Admin sign-in popup.") : SCRIPT.index(
            "// Auto-update:"
        )
    ]
    assert 'loginAgent("manager", AGENT_ASKS)' in popup
    assert (
        "response.status === 401 || response.status === 429) callBouncer("
        in popup
    )
    assert (
        "Give me the correct username and password, or I'm not going anywhere."
        in popup
    )
    assert '"🎉 Welcome back, sir! 🎉"' in popup and "welcomeAdmin();" in popup
    assert (
        ".login-welcome-banner" in STYLES and ".login-agent-bouncer" in STYLES
    )


def test_the_manager_sits_between_priyojit_and_the_rest_of_the_family() -> (
    None
):
    family = SCRIPT[
        SCRIPT.index("function agentFamily()") : SCRIPT.index(
            "function familyVoice"
        )
    ]
    assert (
        'id: "manager", kind: "manager", name: "Admin agent", role: "Manager"'
        in family
    )
    ids = re.findall(r'\bid: "([a-z]+)"', family)
    assert ids[:3] == ["head", "manager", "cop"]
    assert 'kind === "manager"' in SCRIPT and '"manager-tie"' in SCRIPT
    # Each on a row of their own, the rest below them.
    assert (
        ".family-member.family-head, .family-member.family-manager { "
        "grid-column: 1 / -1;" in STYLES
    )


def test_pre_sign_in_admin_routes_declare_their_access_rule() -> None:
    """/admin/session and /admin/logout can't require a sign-in (they run
    before it, or only clear this browser's session), so their access rules are
    declared as route dependencies: same-origin for the popup token, CSRF for
    sign-out."""
    from app.admin import require_session_csrf, require_sign_in_popup

    routes = {route.path: route for route in admin_module.router.routes}
    session_deps = [
        dep.dependency for dep in routes["/admin/session"].dependencies
    ]
    logout_deps = [
        dep.dependency for dep in routes["/admin/logout"].dependencies
    ]
    assert require_sign_in_popup in session_deps
    assert require_session_csrf in logout_deps


def test_session_token_rules_keep_their_order(
    admin_client: TestClient,
) -> None:
    assert (
        admin_client.get("/admin/session").status_code == 403
    )  # not same-origin
    # Admin off explicitly: a bare Settings() reads .env, where a local admin
    # sign-in would make this 200.
    main_module.app.dependency_overrides[admin_module._settings] = lambda: (
        Settings(_env_file=None, admin_username="", admin_password_hash="")
    )
    assert (
        admin_client.get("/admin/session", headers=POPUP).status_code == 404
    )  # admin not configured
    assert (
        admin_client.get("/admin/session").status_code == 404
    )  # 404 still comes first


def test_logout_without_the_csrf_token_is_refused(
    admin_client: TestClient,
) -> None:
    assert (
        admin_client.post("/admin/logout", data={"csrf": "forged"}).status_code
        == 403
    )


def test_resume_upload_form_declares_type_and_size(monkeypatch) -> None:
    """The upload field states its accepted type and the server's limit."""
    from app import index_sync

    def unavailable(settings):
        raise OSError("no database in this test")

    monkeypatch.setattr(index_sync, "read_index_status", unavailable)
    settings = Settings(_env_file=None, admin_max_upload_bytes=5 * 1024 * 1024)
    html = admin_module._resume_section(settings, "token")
    assert "accept='application/pdf,.pdf'" in html
    assert f"data-max-bytes='{5 * 1024 * 1024}'" in html
    assert "(PDF only, up to 5 MB)" in html
    # The conventional hidden field scanners read, before the file input.
    declared = f"name='MAX_FILE_SIZE' value='{5 * 1024 * 1024}'"
    assert declared in html
    assert html.index(declared) < html.index("type='file'")
    script = (
        Path(__file__).resolve().parents[1] / "static" / "admin.js"
    ).read_text(encoding="utf-8")
    assert "input.dataset.maxBytes" in script and "setCustomValidity" in script
