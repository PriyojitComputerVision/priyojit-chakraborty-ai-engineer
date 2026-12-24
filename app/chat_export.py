"""Chat transcript as a PDF: Priyojit's details in the header, page numbers and
the "AI can make mistakes" note in the footer, clickable links, and after the
last answer "End of chat" and a short "About Priyojit".

Source citations ([S#], [P#]) are left out: their resume-viewer links expire
when the resume is re-indexed, so a note points the reader to the resume
itself.

The browser sends the transcript it shows; nothing is stored. Only https links
and links on this site are kept as links; anything else stays plain text.
"""

import re
import unicodedata
import warnings
from datetime import UTC, datetime, timedelta, tzinfo
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field

from app.guardrails import MAX_QUOTE

# Pillow is left out of the install (pyproject [tool.uv]): fpdf2 needs it only
# for images, and this PDF has none. fpdf2 warns once on import without it.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="Pillow could not be imported")
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

NAME = "Priyojit Chakraborty"
TITLE = "Senior AI Engineer · EPAM Systems"
LINKEDIN = "https://www.linkedin.com/in/priyojit-chakraborty-computer-vision/"
GITHUB = "https://github.com/PriyojitComputerVision"
DISCLAIMER = (
    "AI can make mistakes, so do recheck the answers against the resume."
)
# Shown once, above the chat; the PDF and the copied answers say the same.
SOURCES_NOTE = (
    "Source citations are not included, since their links will expire. "
    "For ease, please look at the resume for the details:"
)
END_OF_CHAT = "End of chat"
# Closes the PDF, after "End of chat": the home page's "A little about me" and
# its headline figures (templates/index.html, #about), in the third person
# like the assistant's answers. Keep the two in step.
ABOUT_HEADING = "About Priyojit"
ABOUT = (
    "Priyojit works across agentic AI, RAG and knowledge graphs, the data "
    "platforms beneath them, and multimodal systems, bringing "
    "together thoughtful architecture, practical engineering, and measurable "
    "outcomes. He enjoys leading teams through the messy, meaningful middle "
    "between a promising demo and a dependable product."
)
ABOUT_FACTS = (
    "5.5+ years in AI engineering",
    "50% faster planning & SDLC workflows",
    "7 engineers led on an AI platform",
    "3 cloud ecosystems shipped",
)
# Counted as "Saved chat PDF" (app.downloads).
RESUME_PATH = "/api/resume/download?from=chat-pdf"

MAX_MESSAGES = 80
MAX_TEXT = 6000

ACCENT = (61, 90, 74)
INK = (28, 32, 30)
MUTED = (105, 112, 108)


class ExportSource(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(pattern=r"^[SP]\d{1,3}$")
    page: int = Field(ge=1, le=50)
    # Accepted from older pages; citations are no longer printed.
    quote: str = Field(default="", max_length=MAX_QUOTE)


class ExportMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role: str = Field(pattern=r"^(user|assistant)$")
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    sources: list[ExportSource] = Field(default_factory=list, max_length=20)


class ChatExport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    messages: list[ExportMessage] = Field(
        min_length=1, max_length=MAX_MESSAGES
    )
    # The browser's time zone (e.g. "Asia/Kolkata"), so dates are in the
    # reader's region. Missing or unknown zones fall back to UTC.
    timezone: str = Field(
        default="", max_length=64, pattern=r"^[A-Za-z0-9_+\-/]*$"
    )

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
        offset = (
            f"UTC{'-' if total < 0 else '+'}{abs(total) // 60:02d}:"
            f"{abs(total) % 60:02d}"
        )
        abbreviation = local.tzname() or ""
        if total == 0 and abbreviation in ("UTC", ""):
            return f"{local:%d %b %Y, %H:%M} UTC"
        if abbreviation.isalpha():  # IST, PST, CET, GMT; not "+04"
            return f"{local:%d %b %Y, %H:%M} {abbreviation} ({offset})"
        return f"{local:%d %b %Y, %H:%M} {offset}"


# Core PDF fonts are Latin-1: common typography is mapped, the rest dropped.
_TYPOGRAPHY = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "–": "-",
        "—": "-",
        "‒": "-",
        "−": "-",
        "…": "...",
        "•": "-",
        "·": "-",
        "→": "->",
        "←": "<-",
        "↗": "",
        "⇒": "=>",
        "✓": "",
        "✔": "",
        "★": "*",
        " ": " ",
        " ": " ",
        " ": " ",
        "₹": "Rs ",
    }
)


def _latin1(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.translate(_TYPOGRAPHY))
    return text.encode("latin-1", "ignore").decode("latin-1")


_MARKDOWN_LINK = re.compile(r"\[([^\]\n]{1,200})\]\(([^)\s]{1,500})\)")
# Any citation the model writes: [S1], [S1, S2], [S1-S3], [S1; P2], [S 1].
_CITATION = re.compile(
    r"\s*\[\s*[SP]\s*\d+(?:\s*(?:,|;|-|–|—|and|&)\s*(?:[SP]\s*)?\d+)*\s*\]"
)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


# Contact details become links in the PDF too: mailto: for an email, tel: for
# a phone number (10-15 digits), https for a bare web address.
MAX_MAILTO_LENGTH = 7 + 254  # "mailto:" + the longest valid address
_CONTACT = re.compile(
    # Possessive (++): each part ends where a different character starts, so
    # giving characters back could never help; it also rules out backtracking.
    r"(?<![\w.+-])(?P<email>[\w.+-]++@[\w-]++(?:\.[\w-]++)++)"
    r"|(?<![\w.])(?P<phone>\+?\d(?:[ -]?\d){9,14})(?!\d)"
    r"|(?P<url>(?:https://|www\.)[^\s<>()\]]+|(?<![\w-])(?<![\w-]\.)(?:["
    r"\w-]+\.)+(?:com|in|org|net|io|dev|ai|co)/[^\s<>()\]]*)",
    re.IGNORECASE,
)


def _autolink(text: str) -> str:
    """Plain answer text (already escaped) with contact details as links."""

    def link(match: re.Match[str]) -> str:
        value = match.group(0)
        trailing = re.search(r"[.,;:!?]+$", value)
        tail = trailing.group(0) if trailing else ""
        value = value[: len(value) - len(tail)]
        if match.group("email"):
            href = f"mailto:{value}"
        elif match.group("phone"):
            href = "tel:" + re.sub(r"[ -]", "", value)
        else:
            href = (
                value
                if value.lower().startswith("https://")
                else f"https://{value}"
            )
        return f"[{value}]({href}){tail}"

    return _CONTACT.sub(link, text)


def _is_mailto(url: str) -> bool:
    """mailto:local@label.label[...]: checked by splitting, not one nested
    regex.
    """
    if len(url) > MAX_MAILTO_LENGTH or url[:7].lower() != "mailto:":
        return False
    local, at, domain = url[7:].partition("@")
    labels = domain.split(".")
    return (
        bool(at)
        and re.fullmatch(r"[\w.+-]+", local) is not None
        and len(labels) >= 2
        and all(re.fullmatch(r"[\w-]+", label) for label in labels)
    )


def _safe_link(url: str, base_url: str) -> str | None:
    """Absolute https links, links on this site, and mailto:/tel: contacts
    only.
    """
    if url.startswith("/") and not url.startswith("//"):
        return f"{base_url}{url}"
    if _is_mailto(url):
        return url
    if re.fullmatch(r"tel:\+?[\d -]{10,20}", url, re.IGNORECASE):
        return "tel:" + re.sub(r"[ -]", "", url[4:])
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.netloc:
        return url
    return None


def _escape(text: str) -> str:
    # fpdf2 markdown markers that should print literally.
    return re.sub(r"-{2,}", "-", text).replace("__", "_")


def strip_citations(text: str) -> str:
    """The answer without its [S#] / [P#] source markers."""
    return re.sub(r"[ \t]+([.,;:!?])", r"\1", _CITATION.sub("", text))


def _line_markdown(line: str, base_url: str) -> str:
    """An answer line as fpdf2 markdown: **bold** and [text](url) links."""
    pieces: list[str] = []
    position = 0
    for match in _MARKDOWN_LINK.finditer(line):
        pieces.append(_autolink(_escape(line[position : match.start()])))
        label, url = match.group(1), _safe_link(match.group(2), base_url)
        label = _escape(label.replace("[", "(").replace("]", ")"))
        pieces.append(f"[{label}]({url})" if url else label)
        position = match.end()
    pieces.append(_autolink(_escape(line[position:])))
    return "".join(pieces)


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
            ("Resume PDF", f"{self.base_url}{RESUME_PATH}"),
        ):
            self.cell(self.get_string_width(label) + 6, 5, label, link=url)
        self.ln(6)
        self.set_draw_color(*ACCENT)
        self.set_line_width(0.5)
        self.line(
            self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y()
        )
        self.set_y(34)

    def footer(self) -> None:
        self.set_y(-18)
        self.set_draw_color(210, 214, 211)
        self.set_line_width(0.2)
        self.line(
            self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y()
        )
        self.ln(1.5)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(
            0,
            4,
            _latin1(
                f"{NAME} · Resume assistant chat · exported {self.exported}"
            ),
        )
        self.cell(
            0,
            4,
            f"Page {self.page_no()} of {{nb}}",
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.set_font("Helvetica", "I", 7.5)
        self.cell(0, 4, DISCLAIMER, new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _end_of_chat(pdf: FPDF, width: float) -> None:
    """A rule and "End of chat" after the last answer."""
    pdf.set_draw_color(210, 214, 211)
    pdf.set_line_width(0.2)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + width, pdf.get_y())
    pdf.ln(2)
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(*MUTED)
    pdf.cell(
        width, 5, END_OF_CHAT, align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT
    )
    pdf.ln(5)


def _about_section(pdf: FPDF, width: float) -> None:
    """Who Priyojit is, once, after the end of the chat."""
    if pdf.will_page_break(40):  # keep the heading with its text
        pdf.add_page()
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(*ACCENT)
    pdf.cell(0, 6, ABOUT_HEADING, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*INK)
    pdf.multi_cell(
        width, 5.2, _latin1(ABOUT), new_x=XPos.LMARGIN, new_y=YPos.NEXT
    )
    pdf.ln(1)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_text_color(*MUTED)
    pdf.multi_cell(
        width,
        4.6,
        _latin1("  ·  ".join(ABOUT_FACTS)),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )


def build_chat_pdf(
    export: ChatExport, base_url: str, now: datetime | None = None
) -> bytes:
    """Render the about section and the transcript; returns the PDF bytes."""
    base_url = base_url.rstrip("/")
    pdf = _ChatPDF(base_url, export.time_label(now))
    pdf.alias_nb_pages()
    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(*MUTED)
    pdf.multi_cell(
        width,
        4.6,
        f"{SOURCES_NOTE} [Resume PDF]({base_url}{RESUME_PATH})",
        markdown=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(4)
    for message in export.messages:
        is_user = message.role == "user"
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(*(MUTED if is_user else ACCENT))
        pdf.cell(
            0,
            6,
            "You asked" if is_user else "Resume assistant",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_text_color(*INK)
        for raw_line in _latin1(strip_citations(message.text)).splitlines():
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
                _line_markdown(line, base_url),
                markdown=True,
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
        pdf.ln(4)
    _end_of_chat(pdf, width)
    _about_section(pdf, width)
    return bytes(pdf.output())
