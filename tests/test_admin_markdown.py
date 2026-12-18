"""Answers on the admin panel are shown as formatted Markdown, safely."""

from pathlib import Path

import pytest

import app.admin as admin_module
from app.admin_markdown import markdown_html
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


def test_renders_the_answer_subset() -> None:
    html = markdown_html(
        "## Skills\n**Python** and *Go*, `kubectl`\n- one\n- two\n\n1. "
        "first\n2. second"
    )
    assert "<p class='md-h'><strong>Skills</strong></p>" in html
    assert (
        "<strong>Python</strong> and <em>Go</em>, <code>kubectl</code>" in html
    )
    assert "<ul><li>one</li><li>two</li></ul>" in html
    assert "<ol><li>first</li><li>second</li></ol>" in html


def test_links_only_for_web_and_site_paths() -> None:
    html = markdown_html(
        "[CV](/api/resume/download) [Site](https://example.com/a) "
        "[x](javascript:alert(1)) [y](//evil.example)"
    )
    assert (
        '<a href="/api/resume/download" target="_blank" rel="noopener '
        'noreferrer">CV</a>' in html
    )
    assert '<a href="https://example.com/a"' in html
    assert (
        "javascript:" not in html.split("[x]")[0]
        and 'href="javascript' not in html
    )
    assert 'href="//evil' not in html


@pytest.mark.parametrize(
    "text",
    [
        "<script>alert(1)</script>",
        "<img src=x onerror=alert(2)>",
        '**<b onclick="x">bold</b>**',
        '[click](https://a.example/"onmouseover="alert(1))',
        "`<svg onload=alert(3)>`",
    ],
)
def test_never_lets_html_through(text: str) -> None:
    html = markdown_html(text)
    assert (
        "<script" not in html
        and "<img" not in html
        and "<svg" not in html
        and "<b " not in html
    )
    assert 'onmouseover="' not in html


def test_code_spans_keep_markdown_literal() -> None:
    assert markdown_html("`a**b**c`") == "<p><code>a**b**c</code></p>"


def test_chat_history_and_feedback_render_markdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime

    at = datetime(2026, 12, 12, 6, 0, tzinfo=UTC)
    answer = "**EPAM**\n- RAG [S1]\n- Agents"
    monkeypatch.setattr(
        admin_module,
        "list_chat_conversations",
        lambda url, limit: [
            {
                "session": "abc",
                "started_at": at,
                "last_at": at,
                "turns": [
                    {
                        "created_at": at,
                        "question": "Q?",
                        "answer": answer,
                        "outcome": "answered",
                        "pages": [],
                    }
                ],
            }
        ],
    )
    html = admin_module._chats_section(Settings())
    assert (
        "<div class='a md'><p><strong>EPAM</strong></p><ul><li>RAG "
        "[S1]</li><li>Agents</li></ul></div>" in html
    )


def test_admin_js_has_the_same_safe_renderer() -> None:
    source = (ROOT / "static" / "admin.js").read_text(encoding="utf-8")
    assert "const markdown = (text) =>" in source
    assert 'link.rel = "noopener noreferrer";' in source
    assert "(?:https?:\\/\\/|\\/(?!\\/))" in source
