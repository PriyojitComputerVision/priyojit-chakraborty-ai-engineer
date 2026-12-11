"""Chat transcript as a PDF: Priyojit's details in the header, page numbers and
the "AI can make mistakes" note in the footer, clickable links and citations.

The browser sends the transcript it shows; nothing is stored. Only https links
and links on this site are kept as links; anything else stays plain text.
"""

import re
import unicodedata
from datetime import UTC, datetime, timedelta, tzinfo
from urllib.parse import urlencode, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from pydantic import BaseModel, ConfigDict, Field

from app.guardrails import normalize_citations
from app.settings import PROJECT_ROOT

PHOTO = PROJECT_ROOT / "static" / "photo-192.jpg"

NAME = "Priyojit Chakraborty"
TITLE = "Senior AI Engineer · EPAM Systems"
LINKEDIN = "https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/"
GITHUB = "https://github.com/PriyojitComputerVision"
DISCLAIMER = "AI can make mistakes, so do recheck the answers against the resume."

MAX_MESSAGES = 80
MAX_TEXT = 6000

ACCENT = (61, 90, 74)
INK = (28, 32, 30)
MUTED = (105, 112, 108)


class ExportSource(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(pattern=r"^[SP]\d{1,3}$")
    page: int = Field(ge=1, le=50)
    quote: str = Field(default="", max_length=600)


class ExportMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role: str = Field(pattern=r"^(user|assistant)$")
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    sources: list[ExportSource] = Field(default_factory=list, max_length=20)


class ChatExport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    messages: list[ExportMessage] = Field(min_length=1, max_length=MAX_MESSAGES)
    # The browser's time zone (e.g. "Asia/Kolkata"), so dates are in the
    # reader's region. Missing or unknown zones fall back to UTC.
    timezone: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_+\-/]*$")

    def local_time(self, now: datetime | None = None) -> datetime:
        """`now` on the reader's clock (daylight saving included), else UTC."""
        zone: tzinfo = UTC
        if self.timezone:
            try:
                zone = ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError):
                zone = UTC
        return (now or datetime.now(UTC)).astimezone(zone)

    def time_label(self, now: datetime | None = None) -> str:
        """For example "11 Dec 2026, 20:52 IST (UTC+05:30)"."""
        local = self.local_time(now)
        total = int((local.utcoffset() or timedelta()).total_seconds() // 60)
        offset = f"UTC{'-' if total < 0 else '+'}{abs(total) // 60:02d}:{abs(total) % 60:02d}"
        abbreviation = local.tzname() or ""
        if total == 0 and abbreviation in ("UTC", ""):
            return f"{local:%d %b %Y, %H:%M} UTC"
        if abbreviation.isalpha():  # IST, PST, CET, GMT; not "+04"
            return f"{local:%d %b %Y, %H:%M} {abbreviation} ({offset})"
        return f"{local:%d %b %Y, %H:%M} {offset}"


# Core PDF fonts are Latin-1: common typography is mapped, the rest dropped.
_TYPOGRAPHY = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"', "„": '"',
    "–": "-", "—": "-", "‒": "-", "−": "-", "…": "...", "•": "-", "·": "-",
    "→": "->", "←": "<-", "↗": "", "⇒": "=>", "✓": "", "✔": "", "★": "*",
    " ": " ", " ": " ", " ": " ", "₹": "Rs ",
})


def _latin1(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.translate(_TYPOGRAPHY))
    return text.encode("latin-1", "ignore").decode("latin-1")


_MARKDOWN_LINK = re.compile(r"\[([^\]\n]{1,200})\]\(([^)\s]{1,500})\)")
_CITATION = re.compile(r"\[([SP]\d{1,3})\]")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def _safe_link(url: str, base_url: str) -> str | None:
    """Absolute https links and links on this site only."""
    if url.startswith("/") and not url.startswith("//"):
        return f"{base_url}{url}"
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.netloc:
        return url
    return None


def _escape(text: str) -> str:
    # fpdf2 markdown markers that should print literally.
    return re.sub(r"-{2,}", "-", text).replace("__", "_")


def _line_markdown(line: str, sources: dict[str, ExportSource], base_url: str) -> str:
    """One line of an answer as fpdf2 markdown: **bold**, [text](url) links,
    and [S#] citations linking to the cited resume page."""
    pieces: list[str] = []
    position = 0
    for match in _MARKDOWN_LINK.finditer(line):
        pieces.append(_citations(_escape(line[position : match.start()]), sources, base_url))
        label, url = match.group(1), _safe_link(match.group(2), base_url)
        label = _escape(label.replace("[", "(").replace("]", ")"))
        pieces.append(f"[{label}]({url})" if url else label)
        position = match.end()
    pieces.append(_citations(_escape(line[position:]), sources, base_url))
    return "".join(pieces)


def _citations(text: str, sources: dict[str, ExportSource], base_url: str) -> str:
    def link(match: re.Match[str]) -> str:
        source = sources.get(match.group(1))
        if source is None or match.group(1).startswith("P"):
            return ""  # notes have no page; unknown markers are dropped
        query = urlencode({"page": source.page, "quote": source.quote[:300]})
        return f" [({source.id}, p.{source.page})]({base_url}/resume/viewer?{query})"

    return _CITATION.sub(link, text)


class _ChatPDF(FPDF):
    def __init__(self, base_url: str, exported: str) -> None:
        super().__init__(format="A4")
        self.base_url = base_url
        self.exported = exported
        self.set_margins(18, 34, 18)
        self.set_auto_page_break(True, margin=24)
        self.set_title(f"{NAME} - resume assistant chat")
        self.set_author(NAME)
        self.set_creator("Resume assistant")

    def header(self) -> None:
        if PHOTO.is_file():  # Priyojit's photo at the top right, like the site
            self.image(str(PHOTO), x=self.w - self.r_margin - 18, y=9, w=18, h=18)
        self.set_y(10)
        self.set_text_color(*INK)
        self.set_font("Helvetica", "B", 15)
        self.cell(0, 7, NAME, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font("Helvetica", "", 9.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, _latin1(TITLE), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(*ACCENT)
        self.set_font("Helvetica", "U", 8.5)
        for label, url in (
            ("Website", f"{self.base_url}/"),
            ("LinkedIn", LINKEDIN),
            ("GitHub", GITHUB),
            ("Resume PDF", f"{self.base_url}/api/resume/download"),
        ):
            self.cell(self.get_string_width(label) + 6, 5, label, link=url)
        self.ln(6)
        self.set_draw_color(*ACCENT)
        self.set_line_width(0.5)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.set_y(34)

    def footer(self) -> None:
        self.set_y(-18)
        self.set_draw_color(210, 214, 211)
        self.set_line_width(0.2)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(1.5)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 4, _latin1(f"{NAME} · Resume assistant chat · exported {self.exported}"))
        self.cell(0, 4, f"Page {self.page_no()} of {{nb}}", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_font("Helvetica", "I", 7.5)
        self.cell(0, 4, DISCLAIMER, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def build_chat_pdf(export: ChatExport, base_url: str, now: datetime | None = None) -> bytes:
    """Render the transcript; returns the PDF bytes."""
    base_url = base_url.rstrip("/")
    pdf = _ChatPDF(base_url, export.time_label(now))
    pdf.alias_nb_pages()
    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin
    for message in export.messages:
        is_user = message.role == "user"
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(*(MUTED if is_user else ACCENT))
        pdf.cell(0, 6, "You asked" if is_user else "Resume assistant", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_text_color(*INK)
        sources = {source.id: source for source in message.sources}
        for raw_line in _latin1(normalize_citations(message.text)).splitlines():
            line = raw_line.rstrip()
            if not line.strip():
                pdf.ln(2)
                continue
            heading = _HEADING.match(line)
            indent = 0.0
            if heading:
                line = f"**{heading.group(1).strip('*')}**"
            elif _BULLET.match(line):
                line = "- " + _BULLET.sub("", line)
                indent = 4.0
            pdf.set_font("Helvetica", "I" if is_user else "", 10.5)
            pdf.set_x(pdf.l_margin + indent)
            pdf.multi_cell(
                width - indent,
                5.4,
                _line_markdown(line, sources, base_url),
                markdown=True,
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
        pdf.ln(4)
    return bytes(pdf.output())
