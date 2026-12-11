"""Log redaction, direct static-file access, and no HTML injection / console output."""

import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.crawl_protection import is_direct_asset_view
from app.log_redaction import RedactingFormatter, redact

ROOT = Path(__file__).resolve().parents[1]
BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"


# --- log redaction ----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "leaked"),
    [
        ("contact from jane.doe@example.com", "jane.doe@example.com"),
        ("call +91 98765 43210 now", "98765 43210"),
        ("phone 9876543210", "9876543210"),
        ("postgresql://neondb_owner:s3cr3tPass@ep-x.neon.tech/db", "s3cr3tPass"),
        ("Authorization: Bearer abcdefghijklmnop123", "abcdefghijklmnop123"),
        ("key sk-or-v1-0123456789abcdef0123", "sk-or-v1-0123456789abcdef0123"),
        ("aws AKIAABCDEFGHIJKLMNOP", "AKIAABCDEFGHIJKLMNOP"),
        ("https://s3/x.pdf?X-Amz-Signature=deadbeef1234&X-Amz-Credential=AK/2026", "deadbeef1234"),
        ("https://api.render.com/deploy/srv-1?key=hookSecret99", "hookSecret99"),
        ("ADMIN_PASSWORD_HASH=pbkdf2_sha256$600000$salt$hash", "pbkdf2_sha256$600000"),
        ("password='hunter2'", "hunter2"),
        ("session_secret: abc123def", "abc123def"),
    ],
)
def test_redact_masks_secrets_and_personal_data(raw: str, leaked: str) -> None:
    assert leaked not in redact(raw)


def test_redact_masks_visitor_ip_but_keeps_server_addresses() -> None:
    line = '203.0.113.57:5123 - "GET / HTTP/1.1" 200 | running at http://127.0.0.1:8000 on 0.0.0.0'
    cleaned = redact(line)
    assert "203.0.113.57" not in cleaned and "203.0.113.0" in cleaned
    assert "127.0.0.1:8000" in cleaned and "0.0.0.0" in cleaned


def test_redact_leaves_ordinary_text_alone() -> None:
    text = "Re-indexed 42 resume chunks in 1.25 s (version 3.12.4); status=ok"
    assert redact(text) == text


def test_formatter_redacts_arguments_and_tracebacks() -> None:
    formatter = RedactingFormatter("%(message)s")
    try:
        raise RuntimeError("connect failed: postgresql://u:topsecret@host/db")
    except RuntimeError:
        import sys

        record = logging.LogRecord(
            "t", logging.ERROR, __file__, 1, "message from %s", ("a@b.io",), sys.exc_info()
        )
    output = formatter.format(record)
    assert "a@b.io" not in output and "topsecret" not in output
    assert "[email]" in output and "RuntimeError" in output


def test_configure_logging_routes_uvicorn_through_redaction(capsys: pytest.CaptureFixture[str]) -> None:
    from app.logging_config import configure_logging

    configure_logging("INFO")
    logging.getLogger("uvicorn.access").info('%s - "GET /" 200', "198.51.100.23:4000")
    logging.getLogger("app.test").info("visitor wrote from x@y.com")
    err = capsys.readouterr().err
    assert "198.51.100.23" not in err and "198.51.100.0" in err
    assert "x@y.com" not in err and "[email]" in err


def test_no_admin_email_in_upload_log() -> None:
    source = (ROOT / "app" / "admin.py").read_text(encoding="utf-8")
    assert "principal.subject, len(data)" not in source


# --- direct static access ----------------------------------------------------


@pytest.mark.parametrize(
    ("path", "dest", "mode", "blocked"),
    [
        ("/static/app.js", "document", "navigate", True),  # typed in the address bar
        ("/static/og-image.png", "document", "navigate", True),  # banner opened directly
        ("/static/app.js", "iframe", "navigate", True),
        ("/static/app.js", "script", "no-cors", False),  # loaded by the page
        ("/static/styles.css", "style", "no-cors", False),
        ("/static/og-image.png", "image", "no-cors", False),
        ("/static/og-image.png", "", "", False),  # social-preview bot, no Sec-Fetch
        ("/", "document", "navigate", False),  # pages are not affected
    ],
)
def test_is_direct_asset_view(path: str, dest: str, mode: str, blocked: bool) -> None:
    assert is_direct_asset_view(path, dest, mode) is blocked


def test_static_files_cannot_be_opened_directly() -> None:
    client = TestClient(main_module.app)
    navigate = {"User-Agent": BROWSER, "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate"}
    for path in ("/static/app.js", "/static/styles.css", "/static/og-image.png"):
        response = client.get(path, headers=navigate)
        assert response.status_code == 403
        assert "can't be opened directly" in response.text
    as_script = client.get(
        "/static/app.js",
        headers={"User-Agent": BROWSER, "Sec-Fetch-Dest": "script", "Sec-Fetch-Mode": "no-cors"},
    )
    assert as_script.status_code == 200
    assert as_script.headers["cross-origin-resource-policy"] == "same-origin"
    preview_bot = client.get("/static/og-image.png", headers={"User-Agent": "LinkedInBot/1.0"})
    assert preview_bot.status_code == 200


# --- frontend: no HTML injection sinks, no console output ----------------------

FRONTEND = [*sorted((ROOT / "static").glob("*.js")), *sorted((ROOT / "templates").glob("*.html"))]
SINKS = re.compile(
    r"\.innerHTML\s*[+]?=|\.outerHTML\s*=|insertAdjacentHTML|document\.write|\beval\s*\(|new Function\s*\("
)
CONSOLE = re.compile(r"\bconsole\.(log|debug|info|warn|error|trace|dir|table)\s*\(")


@pytest.mark.parametrize("path", FRONTEND, ids=lambda p: p.name)
def test_frontend_has_no_html_injection_sinks(path: Path) -> None:
    assert not SINKS.search(path.read_text(encoding="utf-8")), f"HTML sink in {path.name}"


@pytest.mark.parametrize("path", FRONTEND, ids=lambda p: p.name)
def test_frontend_has_no_console_output(path: Path) -> None:
    assert not CONSOLE.search(path.read_text(encoding="utf-8")), f"console call in {path.name}"


def test_csp_blocks_inline_scripts() -> None:
    response = TestClient(main_module.app).get("/", headers={"User-Agent": BROWSER})
    csp = response.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp and "unsafe-eval" not in csp
