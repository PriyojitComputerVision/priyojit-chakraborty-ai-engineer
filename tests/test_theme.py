"""Light and dark view: the generated colour tokens, the header toggle, and
readability.
"""

import re
from pathlib import Path

import pytest

from scripts import theme_tokens

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
PREFS = (ROOT / "static" / "text-prefs.js").read_text(encoding="utf-8")
SCRIPT = (ROOT / "static" / "app.js").read_text(encoding="utf-8")


def _block(css: str, selector: str) -> dict[str, str]:
    start = css.index(selector + " {")
    body = css[start : css.index("}", start)]
    return dict(re.findall(r"(--[ck]-[0-9a-z-]+): ([^;]+);", body))


@pytest.mark.parametrize(
    "path", theme_tokens.STYLESHEETS, ids=lambda p: p.name
)
def test_stylesheets_are_in_sync_with_the_generator(path: Path) -> None:
    css = path.read_text(encoding="utf-8")
    assert theme_tokens.build(css) == css, "run python -m scripts.theme_tokens"


@pytest.mark.parametrize(
    "path", theme_tokens.STYLESHEETS, ids=lambda p: p.name
)
def test_every_colour_is_a_token_defined_for_both_views(path: Path) -> None:
    css = path.read_text(encoding="utf-8")
    body = theme_tokens.BLOCK.sub("", css, count=1)
    assert not theme_tokens.COLOUR.search(body), (
        "a raw colour outside the theme block"
    )
    dark = _block(css, ":root")
    light = _block(css, ':root[data-theme="light"]')
    for match in theme_tokens.TOKEN.finditer(body):
        name = f"--{match['kind']}-{match['key']}"
        assert name in dark, name
        if match["kind"] == "c":
            assert name in light, name
        else:
            assert name not in light, name  # drawings keep their colours


def test_drawings_and_logos_keep_their_colours() -> None:
    css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
    assert ".cartoon-skin { fill: var(--k-" in css
    assert re.search(r"\.company-logo \{[^}]*background: var\(--k-fff\)", css)


def test_light_values_flip_lightness_and_keep_shadows() -> None:
    assert theme_tokens.light_value("111a19") == "#e5eeed"  # background
    assert (
        theme_tokens.light_value("rgba-0-0-0-0p25") == "rgba(0, 0, 0, 0.25)"
    )  # shadow
    assert theme_tokens.light_value("rgba-255-255-255-0p05").startswith(
        "rgba(0, 0, 0,"
    )


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        for c in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_main_text_is_readable_in_both_views(theme: str) -> None:
    pick = (
        theme_tokens.dark_value
        if theme == "dark"
        else theme_tokens.light_value
    )
    background = pick("111a19")
    assert _contrast(pick("f3f0e8"), background) >= 7  # --ink
    assert _contrast(pick("9caaa3"), background) >= 4.5  # --muted
    assert (
        _contrast(pick("c4d28d"), background) >= 3
    )  # --accent (large text, icons)


def test_the_view_is_set_before_the_page_draws_and_remembered() -> None:
    head = HTML[: HTML.index("</head>")]
    assert (
        '<script src="/static/text-prefs.js"></script>' in head
    )  # not deferred
    assert head.index("text-prefs.js") < head.index("app.js")
    assert 'localStorage.getItem("view.theme")' in PREFS
    assert "prefers-color-scheme: light" in PREFS
    assert "document.documentElement.dataset.theme = theme" in PREFS


def test_the_header_has_the_sun_moon_toggle() -> None:
    assert (
        '<button type="button" class="social-icon theme-toggle" '
        'id="theme-toggle" aria-pressed="false"' in HTML
    )
    assert (
        'class="theme-icon-sun"' in HTML and 'class="theme-icon-moon"' in HTML
    )
    assert 'localStorage.setItem("view.theme", theme)' in SCRIPT
    assert "Switch to ${next} view" in SCRIPT


def test_admin_and_stop_pages_follow_the_view() -> None:
    from app import admin
    from app.stop_page import not_found_page

    assert "text-prefs.js" in admin._page("Admin", "x").body.decode()
    assert "text-prefs.js" in not_found_page().body.decode()
