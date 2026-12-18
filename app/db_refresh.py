"""Keep the Neon Postgres database under its storage limit.

Neon's free plan stops at 0.5 GB. When the database reaches
``DB_REFRESH_AT_BYTES`` (0.4 GB), rows older than ``DB_REFRESH_KEEP_DAYS`` (30)
are deleted from the log-like tables in ``PRUNABLE``; each table that lost rows
is then compacted (``VACUUM FULL``) so the space really comes back. Each refresh
is recorded in ``db_refreshes``, and the admin panel shows a note about the
latest one.

Never pruned: visitor and link counts (they hold the all-time totals), contact
messages (their own retention), certificates, the resume index and the IP
location data (replaced monthly by app.geoip).

Startup maintenance checks once, then every ``CHECK_INTERVAL_SECONDS``.
"""

import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg

from app.sql_guard import guarded_execute, maintenance_session

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 6 * 3600
# (table, time column): the oldest rows go first, the newest days are kept.
PRUNABLE: tuple[tuple[str, str], ...] = (
    ("audit_events", "occurred_at"),
    ("chat_transcripts", "created_at"),
    ("semantic_cache", "created_at"),
    ("answer_feedback", "created_at"),
    ("openrouter_key_usage", "usage_day"),
    ("daily_call_usage", "usage_date"),
)
# The same statements written out, so no SQL is built from strings at run time
# (a test checks they match PRUNABLE).
PRUNE_STATEMENTS: dict[str, str] = {
    "audit_events": "DELETE FROM audit_events WHERE occurred_at < now() - %s * interval '1 day'",
    "chat_transcripts": "DELETE FROM chat_transcripts WHERE created_at < now() - %s * interval '1 day'",
    "semantic_cache": "DELETE FROM semantic_cache WHERE created_at < now() - %s * interval '1 day'",
    "answer_feedback": "DELETE FROM answer_feedback WHERE created_at < now() - %s * interval '1 day'",
    "openrouter_key_usage": "DELETE FROM openrouter_key_usage WHERE usage_day < now() - %s * interval '1 day'",
    "daily_call_usage": "DELETE FROM daily_call_usage WHERE usage_date < now() - %s * interval '1 day'",
}
KEPT = "Visitor and link counts, contact messages, certificates, the resume index and the IP location data were kept."


@dataclass(frozen=True)
class Refresh:
    refreshed_at: datetime
    size_before: int
    size_after: int
    kept_days: int
    rows_deleted: int
    detail: str


def ensure_refresh_table(database_url: str) -> None:
    with maintenance_session(), psycopg.connect(database_url) as connection:
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS db_refreshes (
                id BIGSERIAL PRIMARY KEY,
                refreshed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                size_before BIGINT NOT NULL,
                size_after BIGINT NOT NULL,
                kept_days INTEGER NOT NULL,
                rows_deleted INTEGER NOT NULL,
                detail TEXT NOT NULL
            )
            """,
        )


def database_size(database_url: str) -> int:
    with psycopg.connect(database_url) as connection:
        row = guarded_execute(
            connection, "SELECT pg_database_size(current_database())"
        ).fetchone()
    return int(row[0]) if row else 0


def gigabytes(size: int) -> str:
    return f"{size / 1_000_000_000:.2f} GB"


def _prune(database_url: str, keep_days: int) -> dict[str, int]:
    """Delete rows older than ``keep_days`` from each prunable table; rows per table."""
    deleted: dict[str, int] = {}
    with maintenance_session(), psycopg.connect(database_url) as connection:
        for table, _column in PRUNABLE:
            cursor = guarded_execute(connection, PRUNE_STATEMENTS[table], (keep_days,))
            deleted[table] = max(cursor.rowcount, 0)
    return deleted


def _compact(database_url: str, tables: list[str]) -> None:
    """Give the freed space back (VACUUM can't run inside a transaction)."""
    with maintenance_session(), psycopg.connect(database_url, autocommit=True) as connection:
        for table in tables:
            guarded_execute(connection, f"VACUUM FULL {table}")


def refresh_if_full(database_url: str, limit_bytes: int, keep_days: int) -> Refresh | None:
    """Prune and compact once the database reaches ``limit_bytes``; the refresh made."""
    before = database_size(database_url)
    if before < limit_bytes:
        return None
    deleted = _prune(database_url, keep_days)
    _compact(database_url, [table for table, count in deleted.items() if count])
    after = database_size(database_url)
    detail = " · ".join(f"{table} {count:,}" for table, count in deleted.items() if count)
    total = sum(deleted.values())
    with maintenance_session(), psycopg.connect(database_url) as connection:
        row = guarded_execute(
            connection,
            """
            INSERT INTO db_refreshes (size_before, size_after, kept_days, rows_deleted, detail)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING refreshed_at
            """,
            (before, after, keep_days, total, detail or "nothing old enough to delete"),
        ).fetchone()
    logger.warning(
        "Database refreshed at %s: now %s, %d rows older than %d days deleted.",
        gigabytes(before), gigabytes(after), total, keep_days,
    )
    return Refresh(row[0], before, after, keep_days, total, detail)


def last_refresh(database_url: str) -> Refresh | None:
    with psycopg.connect(database_url) as connection:
        row = guarded_execute(
            connection,
            """
            SELECT refreshed_at, size_before, size_after, kept_days, rows_deleted, detail
            FROM db_refreshes ORDER BY refreshed_at DESC LIMIT 1
            """,
        ).fetchone()
    return Refresh(row[0], int(row[1]), int(row[2]), int(row[3]), int(row[4]), str(row[5])) if row else None


def start_size_watch(settings: Any) -> threading.Thread:
    """Check now, then every CHECK_INTERVAL_SECONDS, in a daemon thread."""
    stop = threading.Event()

    def watch() -> None:
        while True:
            try:
                refresh_if_full(
                    settings.database_url,
                    settings.db_refresh_at_bytes,
                    settings.db_refresh_keep_days,
                )
            except psycopg.Error:
                logger.warning("Database size check failed.", exc_info=True)
            if stop.wait(CHECK_INTERVAL_SECONDS):
                return

    thread = threading.Thread(target=watch, daemon=True, name="db-size-watch")
    thread.start()
    return thread
