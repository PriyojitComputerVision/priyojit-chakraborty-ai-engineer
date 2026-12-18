"""The "Page not found" (404) and "Not allowed" (403) pages a browser sees."""

import pytest
from fastapi.testclient import TestClient

import app.admin as admin_module
import app.main as main_module
from app.admin import hash_password
from app.settings import Settings

BROWSER = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
}


@pytest.fixture
def admin_configured():
    """An admin account exists (CI has none in its environment; without one
    /admin is a 404).
    """
    configured = Settings(
        admin_username="owner@example.com",
        admin_password_hash=hash_password("s3cret-pass", 1000),
    )
    main_module.app.dependency_overrides[admin_module._settings] = lambda: (
        configured
    )
    yield
    main_module.app.dependency_overrides.pop(admin_module._settings, None)


@pytest.mark.parametrize(
    "path",
    ["/no-such-page", "/admin-panel", "/wp-login.php", "/resume/old-link"],
)
def test_unknown_pages_show_not_found_and_not_allowed(path: str) -> None:
    page = TestClient(main_module.app).get(path, headers=BROWSER)
    assert page.status_code == 404
    assert page.headers["content-type"].startswith("text/html")
    assert "Page not found" in page.text and "not allowed" in page.text
    assert (
        "Bruno · Security" in page.text
        and "Are you lost? Wrong page: 404" in page.text
    )  # the bouncer says so
    assert "href='/'" in page.text  # the way back
    assert (
        page.headers["cache-control"] == "no-store"
        and "noindex" in page.headers["x-robots-tag"]
    )


def test_api_calls_and_files_keep_the_json_404() -> None:
    client = TestClient(main_module.app)
    for path in ("/api/no-such-endpoint", "/static/no-such-file.png"):
        response = client.get(path, headers=BROWSER)
        assert response.status_code == 404
        assert response.headers["content-type"].startswith(
            "application/json"
        ), path
    assert client.get(
        "/no-such-page", headers={"Accept": "application/json"}
    ).json() == {"detail": "Not Found"}


def test_other_errors_are_unchanged() -> None:
    client = TestClient(main_module.app)
    response = client.post("/no-such-page", headers=BROWSER)  # not a page view
    assert (
        response.status_code in (404, 405)
        and "Page not found" not in response.text
    )


def test_stop_pages_escape_and_link_versioned_assets() -> None:
    from app.stop_page import not_allowed_page, not_found_page

    for page, code in ((not_found_page(), 404), (not_allowed_page(), 403)):
        html = page.body.decode()
        assert page.status_code == code and "<script>alert" not in html
        assert "/static/admin.css" in html and "/static/text-prefs.js" in html
        assert "<form" not in html and "password" not in html.lower()


@pytest.mark.usefixtures("admin_configured")
def test_bruno_says_not_allowed_on_admin() -> None:
    page = TestClient(main_module.app).get("/admin", headers=BROWSER)
    assert page.status_code == 403
    assert "Bruno · Security" in page.text and "Not allowed: 403" in page.text
    assert (
        "data-figure='bouncer'" in page.text
        and "/static/admin-agent.js" in page.text
    )
    assert (
        "office-angry" in page.text
        and "HEY!" in page.text
        and "NOW!" in page.text
    )  # he's angry


def test_bruno_is_calm_on_a_wrong_page() -> None:
    page = TestClient(main_module.app).get("/no-such-page", headers=BROWSER)
    assert "office-angry" not in page.text and "HEY!" not in page.text


@pytest.mark.parametrize(
    ("path", "guide"),
    [("/no-such-page", "follow me"), ("/admin", "escorting you")],
)
@pytest.mark.usefixtures("admin_configured")
def test_bruno_walks_the_visitor_home(path: str, guide: str) -> None:
    page = TestClient(main_module.app).get(path, headers=BROWSER)
    assert page.status_code in (403, 404)  # still an error status, never a 3xx
    assert (
        "<meta http-equiv='refresh' content='10;url=/'>" in page.text
    )  # works without JS
    assert (
        "Taking you to the home page in <span data-countdown>10</span> seconds"
        in page.text
    )
    assert guide in page.text and "home page" in page.text
    assert "href='/'" in page.text  # or go now


def test_redirect_delay_comes_from_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STOP_PAGE_REDIRECT_SECONDS", "5")
    assert Settings().stop_page_redirect_seconds == 5
    from app.stop_page import not_found_page

    assert "content='5;url=/'" in not_found_page(5).body.decode()


def test_countdown_script_uses_text_only() -> None:
    from pathlib import Path

    script = (
        Path(__file__).resolve().parents[1] / "static" / "admin-agent.js"
    ).read_text(encoding="utf-8")
    block = script[
        script.index("const redirect = document.querySelector") : script.index(
            'if (office.dataset.scene !== "desk")'
        )
    ]
    assert "countdown.textContent" in block and "innerHTML" not in block
    assert (
        "location" not in block
    )  # the meta refresh does the redirect, to "/" only
