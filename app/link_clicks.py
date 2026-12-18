"""Resume PDF downloads and clicks on Priyojit's profile links, counted in
PostgreSQL.

For the admin panel only. Two kinds of event share one table:

* **Resume downloads.** Every link to the PDF goes through
  /api/resume/download, so every download is counted, whichever URL it came
  from: the site's own buttons carry a short ?from= tag (header, hero, chat,
  ...), and an untagged request is put down to the site that sent it (for
  example linkedin.com), this site, or a direct link (typed, bookmarked, or
  opened from an app or a PDF).
* **Profile and project link clicks.** The page reports a click on a LinkedIn,
  GitHub, email or phone link, or on pentest-agent's PyPI page or pepy.tech
  downloads badge (POST /api/clicks) with where it was, on the website or in
  the chatbot (a link in an answer or in the chat window). Counted once per
  browser, link, place (website or chatbot) and day, so clicking again does not
  inflate it.

The admin panel shows both kinds split into website and chatbot.

Only the link, a place label and the time are stored: no IP address, no visitor
ID, no email or phone number. Known bots and crawlers are not counted.
Recording is best effort: a database problem never stops a download or a click.
"""

import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlsplit

import psycopg

from app.sql_guard import guarded_execute, maintenance_session
from app.visitors import is_bot

logger = logging.getLogger(__name__)

RESUME = "resume_pdf"
# Profile links, and pentest-agent's PyPI page and pepy.tech downloads badge,
# that the page reports, and how the admin panel names them.
TARGETS = {
    "linkedin": "LinkedIn",
    "github": "GitHub",
    "email": "Email",
    "phone": "Phone",
    "pypi": "PyPI (pentest-agent)",
    "pepy": "pepy.tech downloads (pentest-agent)",
}
TARGET_LABELS = {RESUME: "Resume PDF", **TARGETS}

# ?from= tags on the site's own resume links.
DOWNLOAD_SOURCES = {
    "header": "Header button",
    "hero": "Hero button",
    "chat": "Chat window link",
    "answer": "Link in a chat answer",
    "copied": "Copied answer",
    "chat-pdf": "Saved chat PDF",
    "viewer": "PDF viewer page",
}
# Where on the page a profile link was clicked.
CLICK_PLACES = {
    "header": "Header",
    "contact": "Contact section",
    "work": "Selected work",
    "answer": "Chat answer",
    "chat": "Chat window",
    "family": "Agent family",
    "footer": "Footer",
    "page": "Elsewhere on the page",
}
# Places and download sources that are inside the chatbot; everything else is
# the website.
CHATBOT_LABELS = frozenset(
    {
        CLICK_PLACES["answer"],
        CLICK_PLACES["chat"],
        DOWNLOAD_SOURCES["chat"],
        DOWNLOAD_SOURCES["answer"],
        DOWNLOAD_SOURCES["copied"],
        DOWNLOAD_SOURCES["chat-pdf"],
    }
)
SITE = "Elsewhere on this site"
DIRECT = "Direct link (typed, bookmarked or shared)"
# A referring host, as stored: lowercase letters, digits, dots and hyphens.
HOST = re.compile(r"^[a-z0-9.-]{1,80}$")
TOP_SOURCES = 8


@dataclass(frozen=True)
class LinkCounts:
    total: int
    today: int
    sources: list[tuple[str, int]]
    chatbot: int = 0
    chatbot_today: int = 0

    @property
    def website(self) -> int:
        return self.total - self.chatbot

    @property
    def website_today(self) -> int:
        return self.today - self.chatbot_today


def in_chatbot(label: str) -> bool:
    return label in CHATBOT_LABELS


def ensure_link_clicks_table(database_url: str) -> None:
    with maintenance_session(), psycopg.connect(database_url) as connection:
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS link_clicks (
                id BIGSERIAL PRIMARY KEY,
                click_day DATE NOT NULL,
                target TEXT NOT NULL,
                source TEXT NOT NULL,
                clicked_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """,
        )
        guarded_execute(
            connection,
            "CREATE INDEX IF NOT EXISTS link_clicks_target_day_idx ON "
            "link_clicks (target, click_day)",
        )


def download_source(
    tag: str | None, referer: str | None, own_host: str
) -> str:
    """The label a download is counted under (never raw request text, except a
    vetted host).
    """
    if tag in DOWNLOAD_SOURCES:
        return DOWNLOAD_SOURCES[tag]
    if not referer:
        return DIRECT
    try:
        host = (urlsplit(referer).hostname or "").lower()
    except ValueError:
        return DIRECT
    if not host:
        return DIRECT
    if host == own_host.lower().split(":")[0]:
        return SITE
    host = host.removeprefix("www.")
    if host in {"lnkd.in", "linkedin.com"} or host.endswith(".linkedin.com"):
        return "linkedin.com"
    return host if HOST.fullmatch(host) else DIRECT


def download_to_record(
    tag: str | None, referer: str | None, own_host: str, user_agent: str
) -> str | None:
    """The source to record for a resume download, or None for a bot."""
    if is_bot(user_agent):
        return None
    return download_source(tag, referer, own_host)


def click_to_record(
    session: dict[str, Any],
    target: str,
    place: str,
    user_agent: str,
    today: date,
) -> tuple[str, str] | None:
    """(target, place label) to record for a profile link click, or None.

    None for an unknown link, a bot, or a link this browser already clicked
    today in the same part of the site (the website and the chatbot are counted
    apart).
    """
    if target not in TARGETS or is_bot(user_agent):
        return None
    label = CLICK_PLACES.get(place, CLICK_PLACES["page"])
    key = f"{target}:{'chatbot' if in_chatbot(label) else 'website'}"
    clicked = session.get("links_clicked")
    if (
        not isinstance(clicked, dict)
        or clicked.get("day") != today.isoformat()
    ):
        clicked = {"day": today.isoformat(), "links": []}
    if key in clicked["links"]:
        return None
    clicked["links"] = [*clicked["links"], key]
    session["links_clicked"] = clicked
    return target, label


def record_link_event(
    database_url: str, target: str, source: str, today: date
) -> None:
    if not database_url:
        return
    try:
        with psycopg.connect(database_url) as connection:
            guarded_execute(
                connection,
                "INSERT INTO link_clicks (click_day, target, source) VALUES "
                "(%s, %s, %s)",
                (today, target, source),
            )
    except psycopg.Error:
        logger.warning("Could not record a link click.", exc_info=True)


def record_download(database_url: str, source: str, today: date) -> None:
    record_link_event(database_url, RESUME, source, today)


def link_counts(database_url: str, today: date) -> dict[str, LinkCounts]:
    """Per link (resume_pdf, linkedin, ...): all time, today, the busiest
    sources, and how many of them were in the chatbot."""
    with psycopg.connect(database_url) as connection:
        totals = guarded_execute(
            connection,
            """
            SELECT target, count(*), count(*) FILTER (WHERE click_day = %s)
            FROM link_clicks GROUP BY target
            """,
            (today,),
        ).fetchall()
        sources = guarded_execute(
            connection,
            """
            SELECT target, source, count(*) AS n, count(*) FILTER (WHERE
            click_day = %s)
            FROM link_clicks GROUP BY target, source ORDER BY target, n DESC,
            source
            """,
            (today,),
        ).fetchall()
    by_target: dict[str, list[tuple[str, int]]] = {}
    chatbot: dict[str, list[int]] = {}
    for target, source, count, today_count in sources:
        rows = by_target.setdefault(str(target), [])
        if len(rows) < TOP_SOURCES:
            rows.append((str(source), int(count)))
        if in_chatbot(str(source)):
            split = chatbot.setdefault(str(target), [0, 0])
            split[0] += int(count)
            split[1] += int(today_count or 0)
    counts = {target: LinkCounts(0, 0, []) for target in TARGET_LABELS}
    for target, total, today_count in totals:
        if str(target) in counts:
            in_chat = chatbot.get(str(target), [0, 0])
            counts[str(target)] = LinkCounts(
                total=int(total or 0),
                today=int(today_count or 0),
                sources=by_target.get(str(target), []),
                chatbot=in_chat[0],
                chatbot_today=in_chat[1],
            )
    return counts
