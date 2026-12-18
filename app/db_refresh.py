"""Keep the Neon Postgres database under its storage limit.

Neon's free plan stops at 0.5 GB. When the database reaches
``DB_REFRESH_AT_BYTES`` (0.4 GB), rows older than ``DB_REFRESH_KEEP_DAYS`` (30)
are deleted from the log-like tables in ``PRUNABLE``; each table that lost rows
is then compacted (``VACUUM FULL``) so the space really comes back. Each
refresh is recorded in ``db_refreshes``, and the admin panel shows a note about
the latest one.

Never pruned: visitor and link counts (they hold the all-time totals), contact
messages (their own retention), certificates, the resume index and the IP
location data (replaced monthly by app.geoip).

Startup maintenance checks once, then every ``DB_REFRESH_CHECK_HOURS``.
"""

import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg

from app.sql_guard import guarded_execute, maintenance_session

logger = logging.getLogger(__name__)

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
    "audit_events": "DELETE FROM audit_events WHERE occurred_at < now() - "
    "%s * interval '1 day'",
    "chat_transcripts": "DELETE FROM chat_transcripts WHERE created_at < "
    "now() - %s * interval '1 day'",
    "semantic_cache": "DELETE FROM semantic_cache WHERE created_at < now() "
    "- %s * interval '1 day'",
    "answer_feedback": "DELETE FROM answer_feedback WHERE created_at < "
    "now() - %s * interval '1 day'",
    "openrouter_key_usage": "DELETE FROM openrouter_key_usage WHERE "
    "usage_day < now() - %s * interval '1 day'",
    "daily_call_usage": "DELETE FROM daily_call_usage WHERE usage_date < "
    "now() - %s * interval '1 day'",
}
AUTOMATIC = "automatic"
BY_ADMIN = "admin"
KEPT = (
    "Visitor and link counts, contact messages, certificates, the resume "
    "index and the IP location data were kept."
)


@dataclass(frozen=True)
class Refresh:
    refreshed_at: datetime
    size_before: int
    size_after: int
    kept_days: int
    rows_deleted: int
    detail: str
    triggered_by: str = AUTOMATIC


# One refresh at a time: the size watch and the admin's button share it.
_refresh_lock = threading.Lock()
_last_error: str | None = None


def refresh_running() -> bool:
    return _refresh_lock.locked()


def last_refresh_error() -> str | None:
    """Why the latest refresh failed, in plain words, or None."""
    return _last_error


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
        guarded_execute(
            connection,
            "ALTER TABLE db_refreshes ADD COLUMN IF NOT EXISTS triggered_by "
            "TEXT NOT NULL DEFAULT 'automatic'",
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
    """Delete rows older than ``keep_days`` from each prunable table; rows per
    table.
    """
    deleted: dict[str, int] = {}
    with maintenance_session(), psycopg.connect(database_url) as connection:
        for table, _column in PRUNABLE:
            cursor = guarded_execute(
                connection, PRUNE_STATEMENTS[table], (keep_days,)
            )
            deleted[table] = max(cursor.rowcount, 0)
    return deleted


def _compact(database_url: str, tables: list[str]) -> None:
    """Give the freed space back (VACUUM can't run inside a transaction)."""
    with (
        maintenance_session(),
        psycopg.connect(database_url, autocommit=True) as connection,
    ):
        for table in tables:
            guarded_execute(connection, f"VACUUM FULL {table}")


def refresh_if_full(
    database_url: str, limit_bytes: int, keep_days: int
) -> Refresh | None:
    """Prune and compact once the database reaches ``limit_bytes``; the refresh
    made.
    """
    if not _refresh_lock.acquire(blocking=False):
        return None  # the admin's refresh is running
    try:
        before = database_size(database_url)
        if before < limit_bytes:
            return None
        return _refresh(database_url, keep_days, before, AUTOMATIC)
    finally:
        _refresh_lock.release()


def _admin_refresh(database_url: str, keep_days: int) -> None:
    global _last_error
    try:
        _refresh(
            database_url, keep_days, database_size(database_url), BY_ADMIN
        )
        _last_error = None
    except psycopg.Error as error:
        _last_error = f"The database refresh failed ({type(error).__name__})."
        logger.warning("Admin database refresh failed.", exc_info=True)
    finally:
        _refresh_lock.release()


def start_admin_refresh(database_url: str, keep_days: int) -> bool:
    """Prune and compact now, whatever the size, in the background.
    False if a refresh is already running."""
    if not _refresh_lock.acquire(blocking=False):
        return False
    try:
        threading.Thread(
            target=_admin_refresh,
            args=(database_url, keep_days),
            daemon=True,
            name="db-admin-refresh",
        ).start()
    except RuntimeError:
        _refresh_lock.release()
        raise
    return True


def _refresh(
    database_url: str, keep_days: int, before: int, triggered_by: str
) -> Refresh:
    deleted = _prune(database_url, keep_days)
    _compact(
        database_url, [table for table, count in deleted.items() if count]
    )
    after = database_size(database_url)
    detail = " · ".join(
        f"{table} {count:,}" for table, count in deleted.items() if count
    )
    total = sum(deleted.values())
    with maintenance_session(), psycopg.connect(database_url) as connection:
        row = guarded_execute(
            connection,
            """
            INSERT INTO db_refreshes
                (size_before, size_after, kept_days, rows_deleted, detail,
                triggered_by)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING refreshed_at
            """,
            (
                before,
                after,
                keep_days,
                total,
                detail or "nothing old enough to delete",
                triggered_by,
            ),
        ).fetchone()
    logger.warning(
        "Database refreshed (%s) at %s: now %s, %d rows older than %d days "
        "deleted.",
        triggered_by,
        gigabytes(before),
        gigabytes(after),
        total,
        keep_days,
    )
    return Refresh(
        row[0], before, after, keep_days, total, detail, triggered_by
    )


def last_refresh(database_url: str) -> Refresh | None:
    with psycopg.connect(database_url) as connection:
        row = guarded_execute(
            connection,
            """
            SELECT refreshed_at, size_before, size_after, kept_days,
            rows_deleted, detail, triggered_by
            FROM db_refreshes ORDER BY refreshed_at DESC LIMIT 1
            """,
        ).fetchone()
    if not row:
        return None
    return Refresh(
        row[0],
        int(row[1]),
        int(row[2]),
        int(row[3]),
        int(row[4]),
        str(row[5]),
        str(row[6]),
    )


def start_size_watch(settings: Any) -> threading.Thread:
    """Check now, then every DB_REFRESH_CHECK_HOURS, in a daemon thread."""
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
            if stop.wait(settings.db_refresh_check_hours * 3600):
                return

    thread = threading.Thread(target=watch, daemon=True, name="db-size-watch")
    thread.start()
    return thread
