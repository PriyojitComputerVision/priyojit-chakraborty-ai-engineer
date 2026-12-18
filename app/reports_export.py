"""All admin reports in one Excel workbook (``GET /admin/reports.xlsx``).

One sheet per report: a summary, visitors by day, visitor locations (all
places, and each day's places), resume downloads and profile link clicks by
day and source, OpenRouter calls by day, answer feedback, database refreshes
and the loaded IP location data. Read-only queries; dates are IST days.

Visitor text (feedback comments, questions, link sources) is always written as
text, never as a formula: a value starting with ``=``, ``+``, ``-`` or ``@``
gets a leading apostrophe, so Excel can't run it (CSV/formula injection).
Feedback rows carry the redacted question only, never the question as typed or
a session id.
"""

import io
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Any

import psycopg
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.db_refresh import database_size, gigabytes
from app.geoip import ATTRIBUTION as GEOIP_ATTRIBUTION
from app.sql_guard import guarded_execute
from app.usage import IST
from app.visitors import VISITORS_SINCE_LABEL

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
MAX_COLUMN_WIDTH = 60

# (sheet, header, query, uses today's date)
QUERIES: tuple[tuple[str, tuple[str, ...], str, bool], ...] = (
    (
        "Visitors by day",
        ("Day (IST)", "Visitors"),
        (
            "SELECT visit_day, count(*) FROM site_visitors GROUP BY visit_day "
            "ORDER BY visit_day"
        ),
        False,
    ),
    (
        "Visitor locations",
        (
            "Country",
            "State / region",
            "City",
            "Visitors today",
            "Visitors all time",
        ),
        """
        SELECT coalesce(country, CASE WHEN place_status = 'opted_out'
                                      THEN 'Opted out (GPC / Do Not Track)'
                                      ELSE 'Unknown' END),
               region, city,
               count(DISTINCT visitor_digest) FILTER (WHERE visit_day = %s),
               count(DISTINCT visitor_digest) AS total
        FROM site_visitors
        GROUP BY 1, region, city
        ORDER BY total DESC, 1, region, city
        """,
        True,
    ),
    (
        "Locations by day",
        ("Day (IST)", "Country", "State / region", "City", "Visitors"),
        """
        SELECT visit_day,
               coalesce(country, CASE WHEN place_status = 'opted_out'
                                      THEN 'Opted out (GPC / Do Not Track)'
                                      ELSE 'Unknown' END),
               region, city, count(*)
        FROM site_visitors
        GROUP BY visit_day, 2, region, city
        ORDER BY visit_day DESC, count(*) DESC
        """,
        False,
    ),
    (
        "Links by day",
        ("Day (IST)", "Link", "Source", "Clicks"),
        """
        SELECT click_day, target, source, count(*)
        FROM link_clicks
        GROUP BY click_day, target, source
        ORDER BY click_day DESC, target, count(*) DESC
        """,
        False,
    ),
    (
        "Links by source",
        ("Link", "Source", "Today", "All time"),
        """
        SELECT target, source, count(*) FILTER (WHERE click_day = %s),
        count(*) AS total
        FROM link_clicks
        GROUP BY target, source
        ORDER BY target, total DESC, source
        """,
        True,
    ),
    (
        "LLM calls by day",
        ("Day (UTC)", "Calls counted by the site"),
        "SELECT usage_date, calls FROM daily_call_usage ORDER BY usage_date",
        False,
    ),
    (
        "OpenRouter keys by day",
        ("Day (UTC)", "Keys", "Requests used", "Request limit"),
        """
        SELECT usage_day, count(*), sum(used), sum(request_limit)
        FROM openrouter_key_usage
        GROUP BY usage_day
        ORDER BY usage_day
        """,
        False,
    ),
    (
        "Answer feedback",
        (
            "When",
            "Rating",
            "Outcome",
            "Blocked",
            "Comment",
            "Question (redacted)",
        ),
        """
        SELECT created_at, rating, outcome, blocked, comment, question
        FROM answer_feedback
        ORDER BY created_at DESC
        """,
        False,
    ),
    (
        "Database refreshes",
        (
            "When",
            "Size before (bytes)",
            "Size after (bytes)",
            "Kept days",
            "Rows deleted",
            "Detail",
        ),
        """
        SELECT refreshed_at, size_before, size_after, kept_days,
        rows_deleted, detail
        FROM db_refreshes
        ORDER BY refreshed_at DESC
        """,
        False,
    ),
)


def _cell(value: Any) -> Any:
    """Excel-safe value: aware datetimes in IST without a zone; text never a
    formula.
    """
    if isinstance(value, datetime):
        moment = value.astimezone(IST) if value.tzinfo else value
        return moment.replace(tzinfo=None)
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return "'" + value
    return value


def _add_sheet(
    workbook: Workbook,
    title: str,
    header: Sequence[str],
    rows: Iterable[Sequence[Any]],
) -> None:
    sheet = workbook.create_sheet(title=title[:31])
    sheet.append(list(header))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    widths = [len(name) for name in header]
    for row in rows:
        values = [_cell(value) for value in row]
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = (
                    "s"  # text stays text, whatever it starts with
                )
        for index, value in enumerate(values):
            widths[index] = max(
                widths[index], min(len(str(value or "")), MAX_COLUMN_WIDTH)
            )
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width + 2
    sheet.freeze_panes = "A2"


def _summary(
    connection: psycopg.Connection, database_url: str, today: date
) -> list[tuple[str, Any]]:
    visitors = guarded_execute(
        connection,
        """
        SELECT count(DISTINCT visitor_digest), count(*) FILTER (WHERE
        visit_day = %s)
        FROM site_visitors
        """,
        (today,),
    ).fetchone()
    links = guarded_execute(
        connection,
        """
        SELECT count(*) FILTER (WHERE target = 'resume_pdf'),
               count(*) FILTER (WHERE target = 'resume_pdf' AND click_day =
               %s),
               count(*) FILTER (WHERE target <> 'resume_pdf'),
               count(*) FILTER (WHERE target <> 'resume_pdf' AND click_day =
               %s)
        FROM link_clicks
        """,
        (today, today),
    ).fetchone()
    geo = guarded_execute(
        connection,
        "SELECT source_month, imported_at FROM geo_import WHERE id = 1",
    ).fetchone()
    size = database_size(database_url)
    return [
        ("Report date (IST)", today),
        (
            "Generated at (IST)",
            datetime.now(IST).replace(tzinfo=None, microsecond=0),
        ),
        (
            "Visitors, all time (since " + VISITORS_SINCE_LABEL + ")",
            int(visitors[0] or 0),
        ),
        ("Visitors today", int(visitors[1] or 0)),
        ("Resume PDF downloads, all time", int(links[0] or 0)),
        ("Resume PDF downloads today", int(links[1] or 0)),
        ("Profile and project link clicks, all time", int(links[2] or 0)),
        ("Profile and project link clicks today", int(links[3] or 0)),
        ("Database size", gigabytes(size)),
        (
            "IP location data",
            f"{geo[0]} ({GEOIP_ATTRIBUTION}, CC BY 4.0)"
            if geo
            else "not imported yet",
        ),
    ]


def build_workbook(database_url: str, today: date) -> bytes:
    """The workbook as .xlsx bytes."""
    workbook = Workbook()
    workbook.remove(workbook.active)
    with psycopg.connect(database_url) as connection:
        _add_sheet(
            workbook,
            "Summary",
            ("Report", "Value"),
            _summary(connection, database_url, today),
        )
        for title, header, sql, uses_today in QUERIES:
            parameters = (today,) if uses_today else None
            rows = guarded_execute(connection, sql, parameters).fetchall()
            _add_sheet(workbook, title, header, rows)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
