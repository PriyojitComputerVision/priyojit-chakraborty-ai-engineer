"""Visitor location: country, state and city from the IP address, looked up in
the app's own Postgres database.

Data: IP Geolocation by DB-IP (https://db-ip.com), the free monthly "IP to City
Lite" CSV, CC BY 4.0. It is imported into two tables, and the downloaded file
is deleted straight after:

* ``geo_places``: one row per place (country, state, city), about 200,000.
* ``geo_ip_blocks``: the 7 million address ranges in order (adjacent ranges
  with the same place merged), packed ``BLOCK_SIZE`` to a row: start addresses
  as fixed-width bytes and each range's place id. About 100 MB, where one row
  per range with an index would take about 0.7 GB.

``geo_import`` records which month is loaded; startup maintenance re-imports
once it is ``REFRESH_AFTER_DAYS`` old, in one transaction (lookups keep using
the old rows until it commits).

Lookup: the block whose first address is at or below the visitor's, then a
binary search inside it. No address is sent to another service; only the place
is kept (app.visitors), never the address, and it is never logged. A browser
with Global Privacy Control or Do Not Track on is not looked up at all.

Country is almost always right; the city is often the internet provider's
nearest hub rather than the visitor's own town.
"""

import csv
import gzip
import ipaddress
import logging
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import psycopg

from app.country_names import COUNTRY_NAMES
from app.settings import GEOIP_ALLOWED_HOSTS
from app.sql_guard import (
    check_sql,
    current_context,
    guarded_execute,
    maintenance_session,
)

if TYPE_CHECKING:
    from app.settings import Settings

logger = logging.getLogger(__name__)

# Defaults; the app uses GEOIP_DOWNLOAD_URL, GEOIP_DOWNLOAD_MAX_BYTES and
# GEOIP_REFRESH_AFTER_DAYS (app.settings).
DOWNLOAD_URL = "https://download.db-ip.com/free/dbip-city-lite-{month}.csv.gz"
DOWNLOAD_MAX_BYTES = 200_000_000  # the real file is about 85 MB
MAX_REDIRECTS = 3
ATTRIBUTION = "IP Geolocation by DB-IP"
ATTRIBUTION_URL = "https://db-ip.com"
BLOCK_SIZE = 512
WRITE_BATCH = 64
REFRESH_AFTER_DAYS = 35
UNKNOWN_PLACE_ID = 0  # reserved and unassigned addresses ("ZZ")


@dataclass(frozen=True)
class Location:
    country_code: str | None = None
    country: str | None = None
    region: str | None = None
    city: str | None = None
    # "found"; "unknown" (local address, no data, not covered); or
    # "opted_out" (the browser asked not to be tracked: no lookup at all).
    status: str = "unknown"


UNKNOWN = Location()
OPTED_OUT = Location(status="opted_out")


def opted_out(headers: Any) -> bool:
    """Global Privacy Control (Sec-GPC: 1) or Do Not Track (DNT: 1) is on."""
    return (
        headers.get("sec-gpc", "").strip() == "1"
        or headers.get("dnt", "").strip() == "1"
    )


def ensure_geo_tables(database_url: str) -> None:
    with maintenance_session(), psycopg.connect(database_url) as connection:
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS geo_places (
                id INTEGER PRIMARY KEY,
                country_code TEXT NOT NULL,
                country TEXT NOT NULL,
                region TEXT,
                city TEXT
            )
            """,
        )
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS geo_ip_blocks (
                family SMALLINT NOT NULL,
                first_ip BYTEA NOT NULL,
                starts BYTEA NOT NULL,
                place_ids INTEGER[] NOT NULL,
                PRIMARY KEY (family, first_ip)
            )
            """,
        )
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS geo_import (
                id SMALLINT PRIMARY KEY,
                source_month TEXT NOT NULL,
                imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                ranges INTEGER NOT NULL,
                places INTEGER NOT NULL
            )
            """,
        )


# --- lookup
# -----------------------------------------------------------------------------


def _place_in_block(starts: bytes, place_ids: list[int], key: bytes) -> int:
    """The place id of the last range in the block starting at or below
    ``key``.
    """
    width = len(key)
    low, high = 0, len(starts) // width
    while low < high:
        middle = (low + high) // 2
        if starts[middle * width : (middle + 1) * width] <= key:
            low = middle + 1
        else:
            high = middle
    return int(place_ids[low - 1]) if low else UNKNOWN_PLACE_ID


def locate(address: str | None, database_url: str) -> Location:
    """Where ``address`` is, as far as the imported data knows; UNKNOWN for
    local or private addresses, no data yet, or a database error."""
    try:
        ip = ipaddress.ip_address((address or "").strip())
    except ValueError:
        return UNKNOWN
    if not ip.is_global or not database_url:
        return UNKNOWN
    try:
        with psycopg.connect(database_url) as connection:
            block = guarded_execute(
                connection,
                """
                SELECT starts, place_ids FROM geo_ip_blocks
                WHERE family = %s AND first_ip <= %s
                ORDER BY first_ip DESC LIMIT 1
                """,
                (ip.version, ip.packed),
            ).fetchone()
            place_id = (
                _place_in_block(bytes(block[0]), block[1], ip.packed)
                if block
                else 0
            )
            if place_id == UNKNOWN_PLACE_ID:
                return UNKNOWN
            place = guarded_execute(
                connection,
                "SELECT country_code, country, region, city FROM geo_places "
                "WHERE id = %s",
                (place_id,),
            ).fetchone()
    except psycopg.Error:
        logger.warning(
            "Visitor location lookup failed (database error)."
        )  # never the address
        return UNKNOWN
    if not place:
        return UNKNOWN
    return Location(place[0], place[1], place[2], place[3], status="found")


# --- monthly import
# -----------------------------------------------------------------------


def _months(today: date) -> list[str]:
    """This month's file, then last month's (the new one appears early in the
    month).
    """
    previous = date(
        today.year - (today.month == 1), (today.month - 2) % 12 + 1, 1
    )
    return [f"{today:%Y-%m}", f"{previous:%Y-%m}"]


class UnsafeDownload(RuntimeError):
    """The download left the allowed https hosts, or was too large."""


class DownloadTooLarge(UnsafeDownload):
    def __init__(self, size: int) -> None:
        super().__init__(
            f"IP location download over the size limit ({size:,} bytes)"
        )


def _check_hop(request: httpx.Request) -> None:
    """Every request, redirects included: https on an allowed host only."""
    if (
        request.url.scheme != "https"
        or request.url.host not in GEOIP_ALLOWED_HOSTS
    ):
        raise UnsafeDownload(
            "IP location download left the allowed https hosts"
        )


def download(
    folder: Path,
    today: date | None = None,
    url_template: str = DOWNLOAD_URL,
    max_bytes: int = DOWNLOAD_MAX_BYTES,
    transport: httpx.BaseTransport | None = None,
) -> tuple[Path, str]:
    """The newest monthly CSV in ``folder``, and its month
    (``GEOIP_DOWNLOAD_URL``).

    Every hop, redirects included, must be https on an allowed host
    (``GEOIP_ALLOWED_HOSTS``), and the file may not exceed ``max_bytes``
    (``GEOIP_DOWNLOAD_MAX_BYTES``), so a wrong URL or server can't fill the
    disk."""
    last_error: Exception | None = None
    for month in _months(today or datetime.now(UTC).date()):
        target = folder / f"dbip-city-lite-{month}.csv.gz"
        try:
            # httpx fetches http(s) only, unlike urlopen (which also opens
            # file:// URLs).
            with (
                httpx.Client(
                    transport=transport,
                    headers={"User-Agent": "resume-site"},
                    timeout=300,
                    follow_redirects=True,
                    max_redirects=MAX_REDIRECTS,
                    event_hooks={"request": [_check_hop]},
                ) as client,
                client.stream(
                    "GET", url_template.format(month=month)
                ) as response,
                target.open("wb") as out,
            ):
                response.raise_for_status()
                _check_hop(
                    response.request
                )  # the final address, after any redirect
                declared = int(response.headers.get("content-length") or 0)
                if declared > max_bytes:
                    raise DownloadTooLarge(declared)
                written = 0
                for chunk in response.iter_bytes(1 << 20):
                    written += len(chunk)
                    if written > max_bytes:  # no or false Content-Length
                        raise DownloadTooLarge(written)
                    out.write(chunk)
        except (httpx.HTTPError, OSError, UnsafeDownload) as error:
            last_error = error
            target.unlink(missing_ok=True)
            continue
        return target, month
    raise RuntimeError(
        f"Could not download the IP location data: {last_error}"
    )


def _place_key(
    country_code: str, region: str, city: str
) -> tuple[str, str, str | None, str | None] | None:
    country = COUNTRY_NAMES.get(country_code)
    if not country:
        return None  # "ZZ" (reserved) or a code without a name: unknown
    return (country_code, country, region or None, city or None)


def _ranges(
    lines: Iterator[list[str]],
) -> Iterator[tuple[int, bytes, tuple | None]]:
    """(family, first address, place) for each run of adjacent ranges with one
    place.
    """
    last: tuple | None = None
    previous_start = {4: b"", 6: b""}
    for row in lines:
        start, _end, _continent, country_code, region, city = row[:6]
        ip = ipaddress.ip_address(start)
        packed = ip.packed
        if packed <= previous_start[ip.version]:
            raise ValueError("The IP ranges are not in ascending order.")
        previous_start[ip.version] = packed
        place = _place_key(country_code, region, city)
        if (ip.version, place) != last:
            yield ip.version, packed, place
            last = (ip.version, place)


def _write_many(
    connection: psycopg.Connection, sql: str, rows: list[tuple]
) -> None:
    """``executemany`` after guarded_execute's SQL policy check."""
    if not rows:
        return
    check_sql(" ".join(sql.split()), current_context())
    with connection.cursor() as cursor:
        cursor.executemany(sql, rows)


def _load(connection: psycopg.Connection, csv_gz: Path) -> tuple[int, int]:
    """Replace both tables' rows from ``csv_gz``; (ranges, places)."""
    block_sql = (
        "INSERT INTO geo_ip_blocks (family, first_ip, starts, place_ids) "
        "VALUES (%s, %s, %s, %s)"
    )
    guarded_execute(
        connection, "DELETE FROM geo_ip_blocks WHERE family IN (4, 6)"
    )
    guarded_execute(connection, "DELETE FROM geo_places WHERE id > 0")
    places: dict[tuple, int] = {}
    blocks: dict[int, tuple[bytearray, list[int]]] = {
        4: (bytearray(), []),
        6: (bytearray(), []),
    }
    pending: list[tuple] = []
    ranges = 0

    def close_block(family: int) -> None:
        starts, ids = blocks[family]
        if ids:
            width = 4 if family == 4 else 16
            pending.append((family, bytes(starts[:width]), bytes(starts), ids))
            blocks[family] = (bytearray(), [])
        if len(pending) >= WRITE_BATCH:
            _write_many(connection, block_sql, pending)
            pending.clear()

    with gzip.open(csv_gz, "rt", encoding="utf-8", newline="") as handle:
        for family, packed, place in _ranges(csv.reader(handle)):
            place_id = (
                places.setdefault(place, len(places) + 1)
                if place
                else UNKNOWN_PLACE_ID
            )
            starts, ids = blocks[family]
            starts.extend(packed)
            ids.append(place_id)
            ranges += 1
            if len(ids) == BLOCK_SIZE:
                close_block(family)
    for family in (4, 6):
        close_block(family)
    _write_many(connection, block_sql, pending)
    _write_many(
        connection,
        "INSERT INTO geo_places (id, country_code, country, region, city) "
        "VALUES (%s, %s, %s, %s, %s)",
        [(place_id, *place) for place, place_id in places.items()],
    )
    return ranges, len(places)


def import_data(
    database_url: str, csv_gz: Path, month: str
) -> tuple[int, int]:
    """Load one month's CSV in a single transaction; (ranges, places)."""
    with maintenance_session(), psycopg.connect(database_url) as connection:
        ranges, places = _load(connection, csv_gz)
        guarded_execute(
            connection,
            """
            INSERT INTO geo_import (id, source_month, imported_at, ranges,
            places)
            VALUES (1, %s, now(), %s, %s)
            ON CONFLICT (id) DO UPDATE SET source_month =
            EXCLUDED.source_month,
                imported_at = EXCLUDED.imported_at, ranges = EXCLUDED.ranges,
                places = EXCLUDED.places
            """,
            (month, ranges, places),
        )
    return ranges, places


def import_status(database_url: str) -> tuple[str, datetime, int, int] | None:
    """(month, imported at, ranges, places) of the loaded data, or None."""
    with psycopg.connect(database_url) as connection:
        row = guarded_execute(
            connection,
            "SELECT source_month, imported_at, ranges, places FROM "
            "geo_import WHERE id = 1",
        ).fetchone()
    return (str(row[0]), row[1], int(row[2]), int(row[3])) if row else None


def refresh(
    database_url: str,
    *,
    force: bool = False,
    refresh_after_days: int = REFRESH_AFTER_DAYS,
    download_url: str = DOWNLOAD_URL,
    download_max_bytes: int = DOWNLOAD_MAX_BYTES,
) -> bool:
    """Import the newest month if none is loaded or it is
    ``refresh_after_days`` old (``GEOIP_REFRESH_AFTER_DAYS``). True when data
    was imported. The downloaded file is always deleted."""
    ensure_geo_tables(database_url)
    status = import_status(database_url)
    if (
        not force
        and status is not None
        and datetime.now(UTC) - status[1] < timedelta(days=refresh_after_days)
    ):
        return False
    with tempfile.TemporaryDirectory(prefix="dbip-") as folder:
        csv_gz, month = download(
            Path(folder),
            url_template=download_url,
            max_bytes=download_max_bytes,
        )
        ranges, places = import_data(database_url, csv_gz, month)
    logger.info(
        "Imported IP locations for %s: %d ranges, %d places.",
        month,
        ranges,
        places,
    )
    return True


# One import at a time: the daily check and the admin's "Reload" button share
# it.
_import_lock = threading.Lock()
_last_error: str | None = None


def import_running() -> bool:
    return _import_lock.locked()


def last_import_error() -> str | None:
    """Why the latest import failed, in plain words (no address or URL), or
    None.
    """
    return _last_error


def _guarded_refresh(settings: "Settings", *, force: bool) -> bool:
    """refresh() under the lock, never raising; False when it was skipped or
    failed.
    """
    global _last_error
    if not _import_lock.acquire(blocking=False):
        return False  # another import is running
    try:
        imported = refresh(
            settings.database_url,
            force=force,
            refresh_after_days=settings.geoip_refresh_after_days,
            download_url=settings.geoip_download_url,
            download_max_bytes=settings.geoip_download_max_bytes,
        )
        _last_error = None
        return imported
    except (OSError, RuntimeError, ValueError, psycopg.Error) as error:
        _last_error = (
            f"The IP location import failed ({type(error).__name__})."
        )
        logger.warning("IP location import failed.", exc_info=True)
        return False
    finally:
        _import_lock.release()


def start_admin_import(settings: "Settings") -> bool:
    """Re-import now in the background; False if one is already running."""
    if import_running():
        return False
    threading.Thread(
        target=_guarded_refresh,
        args=(settings,),
        kwargs={"force": True},
        daemon=True,
        name="geoip-admin-import",
    ).start()
    return True


def start_refresh_watch(settings: "Settings") -> threading.Thread:
    """Import if needed now, then check every ``GEOIP_CHECK_HOURS`` (the data
    is monthly), in a daemon thread."""

    def watch() -> None:
        while True:
            _guarded_refresh(settings, force=False)
            time.sleep(settings.geoip_check_hours * 3600)

    thread = threading.Thread(
        target=watch, daemon=True, name="geoip-refresh-watch"
    )
    thread.start()
    return thread


def main(arguments: list[str]) -> int:
    from app.settings import Settings

    if arguments[:1] != ["import"]:
        print("usage: python -m app.geoip import", file=sys.stderr)
        return 2
    settings = Settings()
    refresh(
        settings.database_url,
        force=True,
        refresh_after_days=settings.geoip_refresh_after_days,
        download_url=settings.geoip_download_url,
        download_max_bytes=settings.geoip_download_max_bytes,
    )
    status = import_status(settings.database_url)
    print(f"Imported {status} ({ATTRIBUTION}, CC BY 4.0).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
