"""OpenRouter request counts per key per UTC day, kept in PostgreSQL.

The key pool counts requests in memory; this table keeps those counts across
restarts and deployments. Rows are per (UTC day, key digest), so a new day
starts from zero at 00:00 UTC, the same moment OpenRouter's free quota refills.
Keys are stored only as a SHA-256 digest, never in clear.

Writes are additive (`used = used + delta`), so two app instances sharing the
database add up correctly; a floor (`GREATEST`) records "this key is used up"
from OpenRouter's 429 or its own usage figure.
"""

import hashlib
import logging
from dataclasses import dataclass
from datetime import date

import psycopg

from app.sql_guard import guarded_execute, maintenance_session

logger = logging.getLogger(__name__)

KEEP_DAYS = 30


def key_digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


@dataclass
class PendingUsage:
    day: date
    digest: str
    delta: int  # requests counted here since the last write
    floor: int  # the count is at least this (OpenRouter's figure, or used up)
    limit: int


class UsageStore:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def ensure_table(self) -> None:
        with (
            maintenance_session(),
            psycopg.connect(self.database_url) as connection,
        ):
            guarded_execute(
                connection,
                """
                CREATE TABLE IF NOT EXISTS openrouter_key_usage (
                    usage_day DATE NOT NULL,
                    key_digest TEXT NOT NULL,
                    used INTEGER NOT NULL CHECK (used >= 0),
                    request_limit INTEGER NOT NULL CHECK (request_limit > 0),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (usage_day, key_digest)
                )
                """,
            )
            guarded_execute(
                connection,
                "DELETE FROM openrouter_key_usage WHERE usage_day < "
                "%s::date - %s",
                (date.today(), KEEP_DAYS),
            )

    def load(self, day: date) -> dict[str, int]:
        """{key digest: requests used} for that UTC day."""
        with psycopg.connect(self.database_url) as connection:
            rows = guarded_execute(
                connection,
                "SELECT key_digest, used FROM openrouter_key_usage WHERE "
                "usage_day = %s",
                (day,),
            ).fetchall()
        return {digest: int(used) for digest, used in rows}

    def add(self, pending: list[PendingUsage]) -> dict[tuple[date, str], int]:
        """Add the counts; returns the stored totals per (day, digest)."""
        totals: dict[tuple[date, str], int] = {}
        with psycopg.connect(self.database_url) as connection:
            for item in pending:
                row = guarded_execute(
                    connection,
                    """
                    INSERT INTO openrouter_key_usage AS usage
                        (usage_day, key_digest, used, request_limit)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (usage_day, key_digest) DO UPDATE SET
                        used = GREATEST(usage.used + %s, %s),
                        request_limit = EXCLUDED.request_limit,
                        updated_at = now()
                    RETURNING used
                    """,
                    (
                        item.day,
                        item.digest,
                        max(item.delta, item.floor),
                        item.limit,
                        item.delta,
                        item.floor,
                    ),
                ).fetchone()
                if row is not None:
                    totals[(item.day, item.digest)] = int(row[0])
        return totals
