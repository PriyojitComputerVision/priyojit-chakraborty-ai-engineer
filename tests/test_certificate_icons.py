import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import certificates
from app.certificates import brand_icon_host


@pytest.mark.parametrize(
    ("name", "issuer", "host"),
    [
        # Hosted on Credly, credential.net or Oracle's badge viewer: the
        # brand's logo.
        (
            (
                "Certified Partner Specialist - Gemini Enterprise Agent "
                "Development"
            ),
            "Google Cloud",
            "gemini.google.com",
        ),
        (
            "Certified Partner Specialist - Gemini Enterprise Deployment",
            "Google Cloud",
            "gemini.google.com",
        ),
        ("Claude Certified Architect - Foundations", "Anthropic", "claude.ai"),
        ("OpenAI Technical Practitioner", "OpenAI", "openai.com"),
        ("OpenAI Consultative Solutions Practitioner", "OpenAI", "openai.com"),
        (
            "Oracle Cloud Infrastructure AI Foundations",
            "Oracle",
            "www.oracle.com",
        ),
        (
            "Microsoft Azure Fundamentals (AZ-900)",
            "Microsoft",
            "www.microsoft.com",
        ),
        (
            "Databricks - Generative AI Fundamentals",
            "Databricks",
            "www.databricks.com",
        ),
        ("Google Generative AI Certification", "Google", "www.google.com"),
        (
            "Springer Conference Publication - NICE-DT 2023",
            "Springer",
            "link.springer.com",
        ),
        (
            "Some Course",
            "Anthropic",
            "www.anthropic.com",
        ),  # issuer when the name says nothing
        (
            "Some Course",
            "Acme Academy",
            None,
        ),  # unknown: the link's own favicon
    ],
)
def test_each_certificate_shows_its_brands_logo(
    name: str, issuer: str, host: str | None
) -> None:
    assert brand_icon_host(name, issuer) == host


def test_brand_icons_never_come_from_the_badge_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def fake_fetch(url: str, redirects: int = 3) -> tuple[bytes, str] | None:
        asked.append(url)
        return b"png", "image/png"

    monkeypatch.setattr(certificates, "_fetch_image", fake_fetch)
    certificates._ICON_CACHE.clear()
    badge = "https://www.credly.com/badges/e8cab19b/public_url"
    assert certificates.fetch_icon(badge, "Claude", "claude.ai") == (
        b"png",
        "image/png",
    )
    assert asked == [
        "https://www.google.com/s2/favicons?domain=claude.ai&sz=64"
    ]
    asked.clear()
    certificates.fetch_icon("https://academy.example.org/cert/1", "Acme")
    assert asked == [
        "https://academy.example.org/favicon.ico"
    ]  # unknown issuer: the link's site


def test_the_icon_route_uses_the_brand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, str | None]] = []
    monkeypatch.setattr(
        main_module,
        "get_certificate_icon_source",
        lambda _settings, _id: (
            "https://www.credly.com/badges/5533e4a6/public_url",
            (
                "Certified Partner Specialist - Gemini Enterprise Agent "
                "Development"
            ),
            "Google Cloud",
        ),
    )

    def fake_icon(
        url: str, label: str, brand: str | None = None
    ) -> tuple[bytes, str]:
        calls.append((url, label, brand))
        return b"png", "image/png"

    monkeypatch.setattr(main_module, "fetch_icon", fake_icon)
    response = TestClient(main_module.app).get("/api/certificates/5/icon")
    assert response.status_code == 200 and response.content == b"png"
    assert calls[0][2] == "gemini.google.com"
