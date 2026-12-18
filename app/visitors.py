"""Visitor counter: how many people have opened the site, kept in PostgreSQL.

Tilly, the visitor counter agent in the agent family, reports the total; the
admin panel shows it next to today's figure.

A visitor is one browser: a random visitor ID in the signed session cookie
(30 days), stored only as a SHA-256 digest. One row per visitor per day (IST),
so the total is the number of distinct digests and "today" is the rows for
today. Known bots and crawlers are not counted. Recording is best effort: a
database problem never breaks the homepage.

Each day's row also keeps where the visitor was that day: country, state and
city from the IP address (app.geoip, an offline database). The address itself
is never stored. The admin panel ranks the top 10 places. Rows from before
locations were recorded, and addresses the database doesn't know, have no
place.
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

from app.geoip import UNKNOWN, Location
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


# Defaults; the app passes VISITOR_TOP_LOCATIONS and VISITOR_PLACE_RETRIES
# (app.settings).
TOP_LOCATIONS = 10
# Reloads on the same day that may still fill in a missing place (place_retry).
PLACE_RETRIES = 3
LOCATION_COLUMNS = (
    "country_code",
    "country",
    "region",
    "city",
    "place_status",
)


@dataclass(frozen=True)
class VisitorCounts:
    total: int
    today: int


@dataclass(frozen=True)
class PlaceCount:
    """Distinct visitors from one place: ever, and today (IST)."""

    country_code: str | None
    country: str
    region: str | None
    city: str | None
    total: int
    today: int

    @property
    def label(self) -> str:
        return ", ".join(
            part for part in (self.city, self.region, self.country) if part
        )


@dataclass(frozen=True)
class VisitorLocations:
    top: list[PlaceCount]
    unknown_total: (
        int  # no place: before locations were recorded, or not found
    )
    unknown_today: int
    opted_out_total: int = (
        0  # Global Privacy Control / Do Not Track: never looked up
    )
    opted_out_today: int = 0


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
            "CREATE INDEX IF NOT EXISTS site_visitors_digest_idx ON "
            "site_visitors (visitor_digest)",
        )
        # Where each visitor was that day (no address, only the place).
        for column in LOCATION_COLUMNS:
            guarded_execute(
                connection,
                "ALTER TABLE site_visitors ADD COLUMN IF NOT EXISTS "
                f"{column} TEXT",
            )


def is_bot(user_agent: str) -> bool:
    return not user_agent.strip() or bool(BOT_AGENT.search(user_agent))


def visitor_digest(visitor_id: str) -> str:
    return hashlib.sha256(visitor_id.encode("utf-8")).hexdigest()[:32]


def visit_to_record(
    session: dict[str, Any], user_agent: str, today: date
) -> str | None:
    """The digest to record for this page view, or None (bot, or already
    counted today).

    Gives the browser a visitor ID on its first visit and remembers the day it
    was last counted, so the database is written at most once a day per
    visitor.
    """
    if is_bot(user_agent):
        return None
    visitor_id = session.setdefault("visitor_id", secrets.token_urlsafe(18))
    if session.get("visitor_counted_on") == today.isoformat():
        return None
    session["visitor_counted_on"] = today.isoformat()
    return visitor_digest(visitor_id)


def place_retry(
    session: dict[str, Any],
    user_agent: str,
    today: date,
    retries: int = PLACE_RETRIES,
) -> str | None:
    """The digest whose place may still be missing today, or None.

    A visit counted while the IP data was not loaded (or before places existed)
    is stored without a place, and the per-day count keeps later visits out of
    the database. A reload that day may try again, at most ``retries`` times
    (``VISITOR_PLACE_RETRIES``), so a stuck "unknown" can still be filled in.
    """
    if (
        is_bot(user_agent)
        or session.get("visitor_counted_on") != today.isoformat()
    ):
        return None
    visitor_id = session.get("visitor_id")
    tries = session.get("visitor_place_tries")
    used = (
        tries[1]
        if isinstance(tries, list)
        and len(tries) == 2
        and tries[0] == today.isoformat()
        else 0
    )
    if not visitor_id or not isinstance(used, int) or used >= retries:
        return None
    session["visitor_place_tries"] = [today.isoformat(), used + 1]
    return visitor_digest(visitor_id)


def visit_needs_place(database_url: str, digest: str, today: date) -> bool:
    """True when today's row for ``digest`` has no place yet (empty or
    unknown).
    """
    if not database_url:
        return False
    try:
        with psycopg.connect(database_url) as connection:
            row = guarded_execute(
                connection,
                "SELECT place_status FROM site_visitors WHERE visit_day = "
                "%s AND visitor_digest = %s",
                (today, digest),
            ).fetchone()
    except psycopg.Error:
        logger.warning("Could not check a visit's place.", exc_info=True)
        return False
    return row is not None and row[0] in (None, "unknown")


def record_visit(
    database_url: str, digest: str, today: date, location: Location = UNKNOWN
) -> None:
    global _cached
    if not database_url:
        return
    try:
        with psycopg.connect(database_url) as connection:
            guarded_execute(
                connection,
                """
                INSERT INTO site_visitors
                    (visit_day, visitor_digest, country_code, country,
                    region, city, place_status)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (visit_day, visitor_digest) DO UPDATE SET
                    country_code = EXCLUDED.country_code,
                    country = EXCLUDED.country,
                    region = EXCLUDED.region,
                    city = EXCLUDED.city,
                    place_status = EXCLUDED.place_status
                WHERE (site_visitors.place_status IS NULL OR
                site_visitors.place_status = 'unknown')
                    AND EXCLUDED.place_status <> 'unknown'
                """,
                (
                    today,
                    digest,
                    location.country_code,
                    location.country,
                    location.region,
                    location.city,
                    location.status,
                ),
            )
    except psycopg.Error:
        logger.warning("Could not record a site visit.", exc_info=True)
        return
    with _cache_lock:
        _cached = None  # the next read shows this visitor


def visitor_counts(
    database_url: str, today: date, *, fresh: bool = False
) -> VisitorCounts:
    """Distinct visitors ever and today; cached for a minute (the public page
    polls it).
    """
    global _cached
    now = time.monotonic()
    with _cache_lock:
        if (
            not fresh
            and _cached is not None
            and now - _cached[0] < TOTAL_CACHE_SECONDS
        ):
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
    counts = (
        VisitorCounts(total=int(row[0] or 0), today=int(row[1] or 0))
        if row
        else VisitorCounts(0, 0)
    )
    with _cache_lock:
        _cached = (now, counts)
    return counts


def visitor_locations(
    database_url: str, today: date, limit: int = TOP_LOCATIONS
) -> VisitorLocations:
    """The top places by distinct visitors (with today's count), and how many
    visitors have no place. A visitor seen in two places counts in both."""
    with psycopg.connect(database_url) as connection:
        rows = guarded_execute(
            connection,
            """
            SELECT country_code, country, region, city,
                   count(DISTINCT visitor_digest) AS total,
                   count(DISTINCT visitor_digest) FILTER (WHERE visit_day =
                   %s) AS today
            FROM site_visitors
            WHERE country IS NOT NULL
            GROUP BY country_code, country, region, city
            ORDER BY total DESC, today DESC, country, region, city
            LIMIT %s
            """,
            (today, limit),
        ).fetchall()
        unplaced = guarded_execute(
            connection,
            """
            SELECT count(DISTINCT visitor_digest)
                       FILTER (WHERE place_status IS DISTINCT FROM
                       'opted_out'),
                   count(DISTINCT visitor_digest)
                       FILTER (WHERE place_status IS DISTINCT FROM
                       'opted_out' AND visit_day = %s),
                   count(DISTINCT visitor_digest) FILTER (WHERE place_status
                   = 'opted_out'),
                   count(DISTINCT visitor_digest)
                       FILTER (WHERE place_status = 'opted_out' AND visit_day
                       = %s)
            FROM site_visitors
            WHERE country IS NULL
            """,
            (today, today),
        ).fetchone()
    top = [
        PlaceCount(
            country_code=row[0],
            country=str(row[1]),
            region=row[2],
            city=row[3],
            total=int(row[4] or 0),
            today=int(row[5] or 0),
        )
        for row in rows
    ]
    counts = [int(value or 0) for value in (unplaced or (0, 0, 0, 0))]
    return VisitorLocations(
        top=top,
        unknown_total=counts[0],
        unknown_today=counts[1],
        opted_out_total=counts[2],
        opted_out_today=counts[3],
    )


def reset_cache() -> None:
    global _cached
    with _cache_lock:
        _cached = None
