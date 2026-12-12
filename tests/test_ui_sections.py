"""Home page polish: collapsible sections, company logos, agent scenes, the family.

These check the markup and scripts the browser needs; the look itself was
checked in a headless browser (desktop and a touch phone).
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
SCRIPT = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
STYLES = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"}


def test_every_content_section_is_collapsible_but_hero_and_contact_stay_open() -> None:
    sections = re.findall(r"<section [^>]*>", HTML)
    collapsible = [tag for tag in sections if "data-collapsible" in tag]
    assert len(collapsible) == 7
    for tag in sections:
        if 'class="hero' in tag or "contact-section" in tag or "chat-widget" in tag:
            assert "data-collapsible" not in tag
    # Without JavaScript nothing is collapsed: the class is only added by the script.
    assert "is-collapsed" not in HTML
    assert 'classList.add("is-collapsible")' in SCRIPT


def test_sections_open_on_scroll_or_with_the_arrow_and_highlight_on_hover() -> None:
    assert "IntersectionObserver" in SCRIPT
    assert 'el("button", "section-toggle")' in SCRIPT
    assert 'toggle.setAttribute("aria-expanded"' in SCRIPT
    # Jumps open the sections above the target first, so the target isn't pushed down.
    assert "function openSectionFor" in SCRIPT and "function openKeepingPlace" in SCRIPT
    # Hover highlight only where a pointer can hover; touch gets 44px controls.
    assert "@media (hover: hover)" in STYLES and "[data-collapsible]:hover" in STYLES
    assert re.search(r"@media \(pointer: coarse\) \{\s*\.section-toggle \{ width: 44px; height: 44px;", STYLES)
    assert "prefers-reduced-motion" in STYLES


@pytest.mark.parametrize(
    ("company", "logo"),
    [("EPAM Systems", "epam"), ("Accenture", "accenture"), ("Tata Consultancy Services", "tcs")],
)
def test_each_company_has_its_logo(company: str, logo: str) -> None:
    assert re.search(
        rf'<img class="company-logo" src="/static/logos/{logo}\.png" alt="{company} logo"[^>]*>'
        rf'<h3>[^<]+</h3><p><strong class="timeline-company">{company}</strong>',
        HTML,
    )
    data = (ROOT / "static" / "logos" / f"{logo}.png").read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")  # a plain PNG, not an SVG that could carry script
    response = TestClient(app).get(f"/static/logos/{logo}.png", headers=BROWSER)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"


def test_agent_cards_show_named_agents_at_work() -> None:
    for figure in ("coder", "tester", "bouncer"):
        assert f'data-agent-figure="{figure}"' in HTML
    for name in ("Cody, at the keyboard", "Tessa, on the checks", "Bruno, the bouncer"):
        assert name in HTML
    for kind in ("coder", "tester", "certifier"):
        assert f'kind === "{kind}"' in SCRIPT
    assert "agent-role-mark" not in HTML + STYLES  # the old glyphs are gone


def test_certificate_agent_and_cards() -> None:
    assert 'data-agent-figure="certifier"' in HTML
    assert "Vera, the certificate agent" in HTML
    # Honest about the flow: certificates appear only after Priyojit approves them.
    assert "Only the ones he approves appear here" in HTML
    assert HTML.count('<span class="cert-item">') >= 8  # fallback cards before the list loads
    assert 'el("span", "cert-icon")' in SCRIPT and 'el("span", "cert-arrow", "↗")' in SCRIPT
    assert ".cert-list span {" not in STYLES  # the old pill rule would box the card parts


def test_agent_family_includes_the_new_agents() -> None:
    family = SCRIPT[SCRIPT.index("function agentFamily()") : SCRIPT.index("function familyVoice")]
    for member in (
        'id: "coder", kind: "coder", name: "Cody"',
        'id: "tester", kind: "tester", name: "Tessa"',
        'id: "certifier", kind: "certifier", name: "Vera"',
        'id: "bouncer", kind: "bouncer", name: "Bruno", role: "Bouncer and security agent"',
    ):
        assert member in family
    assert len(re.findall(r'\bid: "', family)) == 9
    assert ".family-line { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));" in STYLES


def test_long_question_list_shows_a_few_then_view_all() -> None:
    assert 'id="faq-more" aria-controls="faq-list" aria-expanded="false" hidden' in HTML
    assert "const FAQ_PREVIEW = 4;" in SCRIPT
    assert "trimQuestions();" in SCRIPT
    assert ".faq-button[hidden] { display: none; }" in STYLES


def test_chat_and_contact_fields_check_spelling_with_a_red_underline() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / "templates" / "index.html").read_text(encoding="utf-8")
    css = (root / "static" / "styles.css").read_text(encoding="utf-8")
    for field in ('id="chat-input"', 'id="contact-message"'):
        tag = html[html.index(field) - 60 : html.index(">", html.index(field))]
        assert 'spellcheck="true"' in tag and 'lang="en"' in tag
    assert "#chat-input::spelling-error" in css and "#chat-input::grammar-error" in css
    assert "underline wavy #e5484d" in css


def test_header_stays_on_screen_while_scrolling() -> None:
    # The header is sticky and never slides away, so its links work from anywhere.
    assert "position: sticky;" in STYLES
    assert ".site-header.is-collapsed" not in STYLES
    assert 'siteHeader.classList.add("is-collapsed")' not in SCRIPT
    assert 'siteHeader.classList.toggle("is-scrolled", y > 24)' in SCRIPT


def test_back_to_top_button_shows_after_scrolling_and_hides_with_the_chat() -> None:
    tag = HTML[HTML.index('id="back-to-top"') - 40 : HTML.index(">", HTML.index('id="back-to-top"'))]
    assert 'href="#home"' in tag and 'aria-label="Back to top"' in tag
    assert 'backToTop.classList.toggle("is-visible"' in SCRIPT
    assert 'window.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" })' in SCRIPT
    assert ".back-to-top.is-visible" in STYLES
    assert "html.chat-is-open .back-to-top" in STYLES


def test_footer_shows_the_photo_instead_of_the_pc_wordmark() -> None:
    footer = HTML[HTML.index('<footer class="site-footer'):HTML.index("</footer>")]
    assert 'class="wordmark wordmark-photo"' in footer
    assert 'src="/static/photo-192.jpg"' in footer and 'alt=""' in footer
    assert "aria-label=" in footer
    assert "PC<span>.</span>" not in HTML
    assert ".site-footer .wordmark-photo img" in STYLES
