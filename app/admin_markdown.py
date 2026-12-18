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


class _Blocks:
    """The HTML blocks of an answer, with the open paragraph and list."""

    def __init__(self) -> None:
        self.blocks: list[str] = []
        self.paragraph: list[str] = []
        self.items: list[str] = []
        self.list_tag = ""

    def flush_paragraph(self) -> None:
        if self.paragraph:
            self.blocks.append(
                "<p>"
                + "<br>".join(_inline(line) for line in self.paragraph)
                + "</p>"
            )
            self.paragraph.clear()

    def flush_list(self) -> None:
        if self.items:
            self.blocks.append(
                f"<{self.list_tag}>"
                + "".join(f"<li>{item}</li>" for item in self.items)
                + f"</{self.list_tag}>"
            )
            self.items.clear()
        self.list_tag = ""

    def flush(self) -> None:
        self.flush_paragraph()
        self.flush_list()

    def heading(self, text: str) -> None:
        self.flush()
        self.blocks.append(
            f"<p class='md-h'><strong>{_inline(text)}</strong></p>"
        )

    def list_item(self, tag: str, text: str) -> None:
        self.flush_paragraph()
        if self.list_tag and self.list_tag != tag:
            self.flush_list()
        self.list_tag = tag
        self.items.append(_inline(text))

    def text_line(self, stripped: str) -> None:
        if self.items:
            self.flush_list()
        self.paragraph.append(stripped)


def markdown_html(text: str) -> str:
    """Render an assistant answer (``text``) as safe admin-panel HTML."""
    out = _Blocks()
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped:
            out.flush()
        elif heading := _HEADING.match(stripped):
            out.heading(heading.group(1))
        elif item := _BULLET.match(line) or _NUMBERED.match(line):
            tag = "ul" if item.re is _BULLET else "ol"
            out.list_item(tag, item.group(1))
        else:
            out.text_line(stripped)
    out.flush()
    return "".join(out.blocks)
