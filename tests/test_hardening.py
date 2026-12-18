"""Log redaction, direct static-file access, and no HTML injection / console
output.
"""

import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.crawl_protection import is_direct_asset_view
from app.log_redaction import RedactingFormatter, redact

ROOT = Path(__file__).resolve().parents[1]
BROWSER = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "Chrome/131.0 Safari/537.36"
)


# --- log redaction ----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "leaked"),
    [
        ("contact from jane.doe@example.com", "jane.doe@example.com"),
        ("call +91 98765 43210 now", "98765 43210"),
        ("phone 9876543210", "9876543210"),
        (
            "postgresql://neondb_owner:s3cr3tPass@ep-x.neon.tech/db",
            "s3cr3tPass",
        ),
        ("Authorization: Bearer abcdefghijklmnop123", "abcdefghijklmnop123"),
        ("key sk-or-v1-0123456789abcdef0123", "sk-or-v1-0123456789abcdef0123"),
        ("aws AKIAABCDEFGHIJKLMNOP", "AKIAABCDEFGHIJKLMNOP"),
        (
            (
                "https://s3/x.pdf?X-Amz-Signature=deadbeef1234&X-Amz-Credenti"
                "al=AK/2026"
            ),
            "deadbeef1234",
        ),
        (
            "https://api.render.com/deploy/srv-1?key=hookSecret99",
            "hookSecret99",
        ),
        (
            "ADMIN_PASSWORD_HASH=pbkdf2_sha256$600000$salt$hash",
            "pbkdf2_sha256$600000",
        ),
        ("password='hunter2'", "hunter2"),
        ("session_secret: abc123def", "abc123def"),
    ],
)
def test_redact_masks_secrets_and_personal_data(raw: str, leaked: str) -> None:
    assert leaked not in redact(raw)


def test_redact_masks_visitor_ip_but_keeps_server_addresses() -> None:
    line = (
        '203.0.113.57:5123 - "GET / HTTP/1.1" 200 | running at '
        "http://127.0.0.1:8000 on 0.0.0.0"
    )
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
            "t",
            logging.ERROR,
            __file__,
            1,
            "message from %s",
            ("a@b.io",),
            sys.exc_info(),
        )
    output = formatter.format(record)
    assert "a@b.io" not in output and "topsecret" not in output
    assert "[email]" in output and "RuntimeError" in output


def test_configure_logging_routes_uvicorn_through_redaction(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.logging_config import configure_logging

    configure_logging("INFO")
    logging.getLogger("uvicorn.access").info(
        '%s - "GET /" 200', "198.51.100.23:4000"
    )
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
        (
            "/static/app.js",
            "document",
            "navigate",
            True,
        ),  # typed in the address bar
        (
            "/static/og-image.png",
            "document",
            "navigate",
            True,
        ),  # banner opened directly
        ("/static/app.js", "iframe", "navigate", True),
        ("/static/app.js", "script", "no-cors", False),  # loaded by the page
        ("/static/styles.css", "style", "no-cors", False),
        ("/static/og-image.png", "image", "no-cors", False),
        (
            "/static/og-image.png",
            "",
            "",
            False,
        ),  # social-preview bot, no Sec-Fetch
        ("/", "document", "navigate", False),  # pages are not affected
    ],
)
def test_is_direct_asset_view(
    path: str, dest: str, mode: str, blocked: bool
) -> None:
    assert is_direct_asset_view(path, dest, mode) is blocked


def test_static_files_cannot_be_opened_directly() -> None:
    client = TestClient(main_module.app)
    navigate = {
        "User-Agent": BROWSER,
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
    }
    for path in (
        "/static/app.js",
        "/static/styles.css",
        "/static/og-image.png",
    ):
        response = client.get(path, headers=navigate)
        assert response.status_code == 403
        assert "can't be opened directly" in response.text
    as_script = client.get(
        "/static/app.js",
        headers={
            "User-Agent": BROWSER,
            "Sec-Fetch-Dest": "script",
            "Sec-Fetch-Mode": "no-cors",
        },
    )
    assert as_script.status_code == 200
    assert as_script.headers["cross-origin-resource-policy"] == "same-origin"
    preview_bot = client.get(
        "/static/og-image.png", headers={"User-Agent": "LinkedInBot/1.0"}
    )
    assert preview_bot.status_code == 200


# --- frontend: no HTML injection sinks, no console output
# ----------------------

FRONTEND = [
    *sorted((ROOT / "static").glob("*.js")),
    *sorted((ROOT / "templates").glob("*.html")),
]
SINKS = re.compile(
    r"\.innerHTML\s*[+]?=|\.outerHTML\s*=|insertAdjacentHTML|document"
    r"\.write|\beval\s*\(|new Function\s*\("
)
CONSOLE = re.compile(
    r"\bconsole\.(log|debug|info|warn|error|trace|dir|table)\s*\("
)


@pytest.mark.parametrize("path", FRONTEND, ids=lambda p: p.name)
def test_frontend_has_no_html_injection_sinks(path: Path) -> None:
    assert not SINKS.search(path.read_text(encoding="utf-8")), (
        f"HTML sink in {path.name}"
    )


@pytest.mark.parametrize("path", FRONTEND, ids=lambda p: p.name)
def test_frontend_has_no_console_output(path: Path) -> None:
    assert not CONSOLE.search(path.read_text(encoding="utf-8")), (
        f"console call in {path.name}"
    )


def test_upload_errors_show_fixed_text_not_exception_details() -> None:
    from app.admin import UPLOAD_ERRORS, ResumeUploadError, validate_resume_pdf

    with pytest.raises(ResumeUploadError) as caught:
        validate_resume_pdf(b"not a pdf", 1000)
    assert (
        caught.value.code == "not_pdf"
        and str(caught.value) == UPLOAD_ERRORS["not_pdf"]
    )
    with pytest.raises(ResumeUploadError) as caught:
        validate_resume_pdf(b"%PDF-" + b"x" * 2000, 1000)
    assert caught.value.code == "too_large"
    with pytest.raises(ResumeUploadError) as caught:
        validate_resume_pdf(
            b"%PDF-1.7 garbage that is not a real document", 10_000
        )
    assert caught.value.code in {"unreadable", "no_text"}


def test_citation_redirect_uses_only_validated_page_number(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main_module, "validate_resume_page", lambda settings, page: None
    )
    monkeypatch.setattr(
        main_module, "s3_delivery_available", lambda settings: False
    )
    monkeypatch.setattr(main_module, "_audit_request", lambda *_a, **_k: None)
    client = TestClient(main_module.app, follow_redirects=False)
    response = client.get(
        "/api/resume/page/2", headers={"User-Agent": BROWSER}
    )
    assert response.status_code == 307
    assert response.headers["location"] == "/api/resume/view#page=2"
    assert (
        client.get(
            "/api/resume/page/2abc", headers={"User-Agent": BROWSER}
        ).status_code
        == 422
    )


def test_answer_links_are_restricted_to_trusted_hosts() -> None:
    source = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert (
        "safeExternalUrl(match[3])" in source
        and "link.href = match[3]" not in source
    )
    assert (
        "citationPath(cited, claim, others)" in source
        and "link.href = source.url" not in source
    )
    assert "link.href = item.url" not in source


def test_hsts_on_https_only() -> None:
    secure = TestClient(main_module.app, base_url="https://testserver")
    for path in ("/", "/api/", "/privacy"):
        assert secure.get(path, headers={"User-Agent": BROWSER}).headers[
            "strict-transport-security"
        ] == ("max-age=31536000; includeSubDomains")
    # Browsers ignore it over http; local http://localhost never sends it.
    assert (
        "strict-transport-security"
        not in TestClient(main_module.app)
        .get("/", headers={"User-Agent": BROWSER})
        .headers
    )


def test_refused_crawlers_and_scripts_still_get_security_headers() -> None:
    """Scanners see these 403s, not the pages: they carry every header too."""
    secure = TestClient(main_module.app, base_url="https://testserver")
    for path in (
        "/api/",
        "/admin",
        "/.well-known/",
        "/api/resume/download?from=hero",
    ):
        response = secure.get(
            path, headers={"User-Agent": "python-requests/2.32.3"}
        )
        assert (
            response.status_code == 403 and "Automated access" in response.text
        )
        assert (
            response.headers["content-security-policy"]
            == "default-src 'none'; frame-ancestors 'none'"
        )
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["strict-transport-security"].startswith(
            "max-age=31536000"
        )
        assert (
            response.headers["x-robots-tag"].startswith("noindex")
            and response.headers["cache-control"] == "no-store"
        )


def test_oversized_bodies_are_refused_before_they_are_read() -> None:
    client = TestClient(main_module.app, headers={"User-Agent": BROWSER})
    limit = (
        main_module.session_settings.admin_max_upload_bytes
        + main_module.UPLOAD_FORM_OVERHEAD
    )
    big = {
        "Content-Length": str(limit + 1),
        "Content-Type": "multipart/form-data; boundary=x",
    }
    refused = client.post("/admin/resume", content=b"", headers=big)
    assert (
        refused.status_code == 413
        and refused.headers["x-frame-options"] == "DENY"
    )
    # Any other POST over 8 MB, too.
    huge = {
        "Content-Length": str(main_module.MAX_REQUEST_BYTES + 1),
        "Content-Type": "application/json",
    }
    assert (
        client.post("/api/chat/export", content=b"", headers=huge).status_code
        == 413
    )
    # Under the limit, the route's own checks decide (no sign-in: forbidden).
    small = client.post(
        "/admin/resume",
        files={"file": ("x.php", b"<?php", "application/x-php")},
        data={"csrf": "x" * 32},
    )
    assert small.status_code == 403


def test_upload_without_a_length_is_refused() -> None:
    assert main_module._body_too_large("/admin/resume", None) == (
        "A file upload needs a Content-Length.",
        411,
    )
    assert main_module._body_too_large("/api/chat", None) is None
    assert main_module._body_too_large("/admin/resume", "1000") is None


def test_csp_blocks_inline_scripts() -> None:
    response = TestClient(main_module.app).get(
        "/", headers={"User-Agent": BROWSER}
    )
    csp = response.headers["content-security-policy"]
    assert (
        "script-src 'self'" in csp
        and "unsafe-inline" not in csp
        and "unsafe-eval" not in csp
    )


@pytest.mark.parametrize(
    ("pages", "expected"),
    [
        ([2], "page 2"),
        ([1, 2], "pages 1 and 2"),
        ([1, 2, 3], "pages 1, 2 and 3"),
    ],
)
def test_thought_process_page_wording(pages: list[int], expected: str) -> None:
    assert main_module._page_phrase(pages) == expected


def test_thought_process_has_no_cache_miss_step_or_internal_numbers() -> None:
    source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    assert "No cached answer" not in source
    assert (
        "Relevance {decision" not in source
        and "TTL answer cache" not in source
    )


def test_answer_link_targets_are_rebuilt_from_allowed_characters() -> None:
    """CodeQL js/client-side-unvalidated-url-redirection: answer text from the
    chat stream must never be assigned to href as-is."""
    source = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert "function fromAllowedChars(value, allowed)" in source
    assert "rebuilt += allowed.charAt(position);" in source
    assert (
        "return rest === null ? null : `https://${trusted}${rest}`;" in source
    )
    assert "return `https://${host}${parsed.pathname}" not in source
    assert "return address ? `mailto:${address}` : null;" in source
    assert "return number ? `tel:${number}` : null;" in source
    assert "if (INTERNAL_LINKS.has(raw)) return raw;" not in source
