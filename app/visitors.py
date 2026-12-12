"""Visitor counter: how many people have opened the site, kept in PostgreSQL.

Tilly, the visitor counter agent in the agent family, reports the total; the
admin panel shows it next to today's figure.

A visitor is one browser: a random visitor ID in the signed session cookie
(30 days), stored only as a SHA-256 digest. One row per visitor per day (IST),
so the total is the number of distinct digests and "today" is the rows for
today. Known bots and crawlers are not counted. Recording is best effort: a
database problem never breaks the homepage.
"""

import hashlib
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import psycopg

from app.sql_guard import guarded_execute, maintenance_session

logger = logging.getLogger(__name__)

# Search engines, link previews, uptime checks and scripted clients.
BOT_AGENT = re.compile(
    r"bot|crawl|spider|slurp|preview|monitor|uptime|headless|lighthouse|"
    r"python|curl|wget|httpx|requests|go-http|okhttp|java/|node-fetch|axios",
    re.IGNORECASE,
)
TOTAL_CACHE_SECONDS = 60.0
# The day counting started (no visits before it were recorded).
VISITORS_SINCE = "2026-12-12"
VISITORS_SINCE_LABEL = "12 Dec 2026"


@dataclass(frozen=True)
class VisitorCounts:
    total: int
    today: int


_cache_lock = threading.Lock()
_cached: tuple[float, VisitorCounts] | None = None


def ensure_visitors_table(database_url: str) -> None:
    with maintenance_session(), psycopg.connect(database_url) as connection:
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS site_visitors (
                visit_day DATE NOT NULL,
                visitor_digest TEXT NOT NULL,
                first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (visit_day, visitor_digest)
            )
            """,
        )
        guarded_execute(
            connection,
            "CREATE INDEX IF NOT EXISTS site_visitors_digest_idx ON site_visitors (visitor_digest)",
        )


def is_bot(user_agent: str) -> bool:
    return not user_agent.strip() or bool(BOT_AGENT.search(user_agent))


def visitor_digest(visitor_id: str) -> str:
    return hashlib.sha256(visitor_id.encode("utf-8")).hexdigest()[:32]


def visit_to_record(session: dict[str, Any], user_agent: str, today: date) -> str | None:
    """The digest to record for this page view, or None (bot, or already counted today).

    Gives the browser a visitor ID on its first visit and remembers the day it
    was last counted, so the database is written at most once a day per visitor.
    """
    if is_bot(user_agent):
        return None
    visitor_id = session.setdefault("visitor_id", secrets.token_urlsafe(18))
    if session.get("visitor_counted_on") == today.isoformat():
        return None
    session["visitor_counted_on"] = today.isoformat()
    return visitor_digest(visitor_id)


def record_visit(database_url: str, digest: str, today: date) -> None:
    global _cached
    if not database_url:
        return
    try:
        with psycopg.connect(database_url) as connection:
            guarded_execute(
                connection,
                """
                INSERT INTO site_visitors (visit_day, visitor_digest) VALUES (%s, %s)
                ON CONFLICT (visit_day, visitor_digest) DO NOTHING
                """,
                (today, digest),
            )
    except psycopg.Error:
        logger.warning("Could not record a site visit.", exc_info=True)
        return
    with _cache_lock:
        _cached = None  # the next read shows this visitor


def visitor_counts(database_url: str, today: date, *, fresh: bool = False) -> VisitorCounts:
    """Distinct visitors ever and today; cached for a minute (the public page polls it)."""
    global _cached
    now = time.monotonic()
    with _cache_lock:
        if not fresh and _cached is not None and now - _cached[0] < TOTAL_CACHE_SECONDS:
            return _cached[1]
    with psycopg.connect(database_url) as connection:
        row = guarded_execute(
            connection,
            """
            SELECT count(DISTINCT visitor_digest),
                   count(*) FILTER (WHERE visit_day = %s)
            FROM site_visitors
            """,
            (today,),
        ).fetchone()
    counts = VisitorCounts(total=int(row[0] or 0), today=int(row[1] or 0)) if row else VisitorCounts(0, 0)
    with _cache_lock:
        _cached = (now, counts)
    return counts


def reset_cache() -> None:
    global _cached
    with _cache_lock:
        _cached = None
