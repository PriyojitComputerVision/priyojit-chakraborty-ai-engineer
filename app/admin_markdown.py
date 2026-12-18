"""A small, safe Markdown renderer for answers shown on the admin panel.

The assistant writes its answers in Markdown (bold, lists, headings, links), so
the admin chat history and answer feedback show them formatted, not as raw
``**`` and ``-``. The text is HTML-escaped **first**; only this fixed subset is
then turned into tags:

* ``#``/``##``/``###`` headings (shown as bold lines);
* ``-``, ``*`` and ``1.`` lists;
* ``**bold**``, ``*italic*``, `` `code` ``;
* ``[text](url)`` links, only for ``https://``/``http://`` URLs and this site's
  own paths (``/api/...``), opened with ``rel="noopener noreferrer"``.

Anything else stays as escaped text, so visitor or model text can never add
its own HTML, scripts or attributes. static/admin.js has the same rules for the
live chat refresh (built with DOM nodes, no innerHTML).
"""

import re
from html import escape

_HEADING = re.compile(r"^#{1,6}\s+(.*)$")
_BULLET = re.compile(r"^\s*[-*•]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*\d{1,3}[.)]\s+(.*)$")
_LINK = re.compile(
    r"\[([^\]\n]{1,200})\]\(((?:https?://|/(?!/))[^\s()<>\"']{1,500})\)"
)
_BOLD = re.compile(r"\*\*([^*\s][^*\n]*)\*\*")
_ITALIC = re.compile(r"\*([^*\s][^*\n]*)\*")
_CODE = re.compile(r"`([^`\n]{1,300})`")


def _inline(text: str) -> str:
    """Inline Markdown on one line of plain text; returns safe HTML."""
    out: list[str] = []
    position = 0
    # Code spans first, so ** or [..](..) inside code stays literal.
    for match in _CODE.finditer(text):
        out.append(_inline_no_code(text[position : match.start()]))
        out.append(f"<code>{escape(match.group(1))}</code>")
        position = match.end()
    out.append(_inline_no_code(text[position:]))
    return "".join(out)


def _inline_no_code(text: str) -> str:
    out: list[str] = []
    position = 0
    for match in _LINK.finditer(text):
        out.append(_emphasis(escape(text[position : match.start()])))
        label = _emphasis(escape(match.group(1)))
        url = escape(match.group(2), quote=True)
        out.append(
            f'<a href="{url}" target="_blank" rel="noopener '
            f'noreferrer">{label}</a>'
        )
        position = match.end()
    out.append(_emphasis(escape(text[position:])))
    return "".join(out)


def _emphasis(escaped: str) -> str:
    escaped = _BOLD.sub(r"<strong>\1</strong>", escaped)
    return _ITALIC.sub(r"<em>\1</em>", escaped)


def markdown_html(text: str) -> str:
    """Render an assistant answer (``text``) as safe admin-panel HTML."""
    blocks: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []
    list_tag = ""

    def flush_paragraph() -> None:
        if paragraph:
            blocks.append(
                "<p>"
                + "<br>".join(_inline(line) for line in paragraph)
                + "</p>"
            )
            paragraph.clear()

    def flush_list() -> None:
        nonlocal list_tag
        if items:
            blocks.append(
                f"<{list_tag}>"
                + "".join(f"<li>{item}</li>" for item in items)
                + f"</{list_tag}>"
            )
            items.clear()
        list_tag = ""

    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            flush_list()
            continue
        if heading := _HEADING.match(stripped):
            flush_paragraph()
            flush_list()
            blocks.append(
                f"<p class='md-h'><strong>{_inline(heading.group(1))}"
                "</strong></p>"
            )
            continue
        bullet = _BULLET.match(line)
        item = bullet or _NUMBERED.match(line)
        if item is not None:
            flush_paragraph()
            tag = "ul" if bullet else "ol"
            if list_tag and list_tag != tag:
                flush_list()
            list_tag = tag
            items.append(_inline(item.group(1)))
            continue
        if items:
            flush_list()
        paragraph.append(stripped)
    flush_paragraph()
    flush_list()
    return "".join(blocks)
