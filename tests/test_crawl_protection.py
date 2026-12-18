import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app.main as main_module
from app.crawl_protection import (
    NO_INDEX,
    robots_txt,
    should_block,
    sitemap_xml,
)
from app.settings import Settings

BROWSER = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 "
    "Safari/537.36"
)
GOOGLEBOT = (
    "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
)


@pytest.fixture
def client() -> TestClient:
    return TestClient(main_module.app)


@pytest.mark.parametrize(
    "agent",
    [
        (
            "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; "
            "GPTBot/1.2)"
        ),
        "CCBot/2.0 (https://commoncrawl.org/faq/)",
        "Mozilla/5.0 (compatible; ClaudeBot/1.0)",
        "Mozilla/5.0 (compatible; Bytespider)",
        "PerplexityBot/1.0",
    ],
)
def test_ai_crawlers_are_refused_everywhere(
    client: TestClient, agent: str
) -> None:
    for path in ("/", "/api/faqs", "/api/resume/download", "/sitemap.xml"):
        response = client.get(
            path, headers={"User-Agent": agent}, follow_redirects=False
        )
        assert response.status_code == 403, path
        assert response.headers["X-Robots-Tag"] == NO_INDEX


def test_crawlers_can_still_read_the_rules(client: TestClient) -> None:
    agent = {"User-Agent": "GPTBot/1.2"}
    assert client.get("/robots.txt", headers=agent).status_code == 200
    assert (
        client.get("/.well-known/security.txt", headers=agent).status_code
        == 200
    )


@pytest.mark.parametrize(
    "agent", ["python-requests/2.32", "Wget/1.21", "", "AhrefsBot/7.0"]
)
def test_scrapers_are_refused_on_data_routes(
    client: TestClient, agent: str
) -> None:
    for path in ("/api/faqs", "/api/certificates", "/api/session"):
        assert (
            client.get(path, headers={"User-Agent": agent}).status_code == 403
        )


def test_browsers_and_search_engines_get_the_page(client: TestClient) -> None:
    for agent in (BROWSER, GOOGLEBOT):
        response = client.get("/", headers={"User-Agent": agent})
        assert response.status_code == 200
        assert response.headers["X-Robots-Tag"] == "noarchive, noai, noimageai"
    api = client.get("/api/faqs", headers={"User-Agent": BROWSER})
    assert api.status_code == 200
    assert api.headers["X-Robots-Tag"] == NO_INDEX


def test_uptime_checks_reach_health() -> None:
    assert not should_block("/api/health", "curl/8.5.0")
    assert not should_block("/api/health", "")


def test_robots_txt_blocks_ai_and_data() -> None:
    text = robots_txt("https://example.com", allow_indexing=True)
    ai_block = text.split("\n\n")[0]
    assert "User-agent: GPTBot" in ai_block and "Disallow: /" in ai_block
    general = text.split("User-agent: *")[1]
    for rule in (
        "Allow: /$",
        "Allow: /privacy$",
        "Allow: /static/",
        "Disallow: /",
    ):
        assert rule in general
    # An allowlist: robots.txt is public, so it never names the private paths.
    for private in ("/admin", "/api", ".well-known"):
        assert private not in text
    assert "Sitemap: https://example.com/sitemap.xml" in text

    hidden = robots_txt("https://example.com", allow_indexing=False)
    assert hidden.split("User-agent: *")[1].strip() == "Disallow: /"
    assert "Sitemap:" not in hidden


def test_sitemap_lists_only_the_home_page() -> None:
    xml = sitemap_xml(
        "https://example.com/", allow_indexing=True, lastmod="2026-12-11"
    )
    assert xml.count("<url>") == 1
    assert "<loc>https://example.com/</loc>" in xml
    assert "<lastmod>2026-12-11</lastmod>" in xml
    assert "/api/" not in xml and ".pdf" not in xml
    assert "<url>" not in sitemap_xml(
        "https://example.com", False, "2026-12-11"
    )


def test_security_txt_follows_rfc_9116(client: TestClient) -> None:
    text = client.get("/.well-known/security.txt").text
    for field in (
        "Contact: mailto:",
        "Expires: ",
        "Canonical: ",
        "Preferred-Languages: en",
    ):
        assert field in text
    legacy = client.get("/security.txt", follow_redirects=False)
    assert legacy.status_code == 301
    assert legacy.headers["location"] == "/.well-known/security.txt"


def test_cors_is_same_origin_and_never_sends_credentials(
    client: TestClient,
) -> None:
    preflight = client.options(
        "/api/chat",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in preflight.headers
    simple = client.get(
        "/api/faqs", headers={"Origin": "https://evil.example"}
    )
    assert "access-control-allow-origin" not in simple.headers
    assert "access-control-allow-credentials" not in simple.headers


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "http://example.com",
        "https://*.example.com",
        "https://example.com/path",
        "example.com",
    ],
)
def test_cors_origins_must_be_exact_https(origin: str) -> None:
    with pytest.raises(ValidationError):
        Settings(cors_allowed_origins=[origin])


def test_cors_origins_are_normalised() -> None:
    settings = Settings(
        cors_allowed_origins=["https://Example.com/", "http://localhost:3000"]
    )
    assert settings.cors_allowed_origins == [
        "https://example.com",
        "http://localhost:3000",
    ]


def test_home_page_has_seo_metadata(client: TestClient) -> None:
    import json
    import re

    html = client.get("/", headers={"User-Agent": BROWSER}).text
    base = main_module.session_settings.public_base_url.rstrip("/")
    assert "__PUBLIC_BASE_URL__" not in html
    assert f'<link rel="canonical" href="{base}/">' in html
    assert 'property="og:title"' in html and 'name="description"' in html
    assert "<title>Priyojit Chakraborty — Senior AI Engineer" in html
    data = json.loads(
        re.search(
            r'application/ld\+json">(.*?)</script>', html, re.DOTALL
        ).group(1)
    )
    assert data["mainEntity"]["@type"] == "Person"
    assert data["mainEntity"]["jobTitle"] == "Senior AI Engineer"


def test_privacy_page_and_notices(client: TestClient) -> None:
    page = client.get("/privacy", headers={"User-Agent": BROWSER})
    assert page.status_code == 200
    for phrase in (
        "Privacy notice",
        "OpenRouter",
        "12 months",
        "72 hours",
        "180 days",
    ):
        assert phrase in page.text
    home = client.get("/", headers={"User-Agent": BROWSER}).text
    assert 'class="chat-notice"' in home and 'href="/privacy"' in home


def test_sitemap_works_before_the_pdf_is_restored(
    client: TestClient, tmp_path
) -> None:
    """The PDF isn't in the image; until storage restores it, sitemap.xml still
    answers.
    """
    main_module.app.dependency_overrides[main_module.get_settings] = lambda: (
        Settings(resume_pdf_path=tmp_path / "absent.pdf")
    )
    try:
        response = client.get("/sitemap.xml")
    finally:
        main_module.app.dependency_overrides.clear()
    assert response.status_code == 200


GOOGLE_FILE = "google48879a436794d541.html"
GOOGLE_VERIFIER = "Mozilla/5.0 (compatible; Google-Site-Verification/1.0)"


def _client_with_google_file(name: str) -> TestClient:
    configured = Settings(google_site_verification_file=name)
    main_module.app.dependency_overrides[main_module.get_settings] = lambda: (
        configured
    )
    return TestClient(main_module.app)


def test_google_verification_file_is_served_to_anyone() -> None:
    client = _client_with_google_file(GOOGLE_FILE)
    try:
        for agent in (
            GOOGLE_VERIFIER,
            "",
            "python-requests/2.32",
        ):  # never turned away
            response = client.get(
                f"/{GOOGLE_FILE}", headers={"User-Agent": agent}
            )
            assert response.status_code == 200, agent
            assert response.text == f"google-site-verification: {GOOGLE_FILE}"
            assert response.headers["content-type"].startswith("text/plain")
        other = client.get(
            "/google0000000000000000.html",
            headers={"User-Agent": GOOGLE_VERIFIER},
        )
        assert other.status_code == 404
    finally:
        main_module.app.dependency_overrides.clear()


def test_google_verification_file_is_off_when_unset() -> None:
    client = _client_with_google_file("")
    try:
        assert (
            client.get(
                f"/{GOOGLE_FILE}", headers={"User-Agent": GOOGLE_VERIFIER}
            ).status_code
            == 404
        )
    finally:
        main_module.app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "bad",
    ["../etc/passwd", "google48879a436794d541.html<script>", "index.html"],
)
def test_google_verification_file_setting_only_takes_a_google_file_name(
    bad: str,
) -> None:
    with pytest.raises(ValidationError):
        Settings(google_site_verification_file=bad)
