"""Visitor locations (DB-IP city data imported into Postgres, packed in blocks),
the 0.4 GB database refresh, and the admin's Excel download of every report."""

import gzip
import io
import ipaddress
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Self

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

import app.admin as admin_module
import app.db_refresh as refresh_module
import app.geoip as geoip_module
import app.main as main_module
import app.reports_export as export_module
import app.visitors as visitors_module
from app.access_control import Principal
from app.settings import Settings
from app.sql_guard import check_sql, maintenance_session

BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"
DAY = date(2026, 12, 18)
NO_DATABASE = ""


def _admin() -> Principal:
    return Principal(
        subject="admin",
        roles=frozenset({"admin"}),
        attributes={
            "clearance": "internal",
            "purpose": "resume_maintenance",
            "authenticated": "true",
            "login_at": str(time.time()),
        },
    )


# --- lookup ------------------------------------------------------------------------------


def test_local_private_and_invalid_addresses_are_unknown() -> None:
    for address in ("127.0.0.1", "10.0.0.5", "192.168.1.2", "::1", "testclient", "", None):
        assert geoip_module.locate(address, "postgresql://127.0.0.1:1/unused") == geoip_module.UNKNOWN


def test_no_database_or_a_database_error_means_unknown() -> None:
    assert geoip_module.locate("8.8.8.8", NO_DATABASE) == geoip_module.UNKNOWN
    assert geoip_module.locate("8.8.8.8", "postgresql://127.0.0.1:1/unused") == geoip_module.UNKNOWN


def test_binary_search_inside_a_packed_block() -> None:
    starts = [ipaddress.ip_address(a).packed for a in ("1.0.0.0", "1.0.1.0", "1.0.4.0")]
    block, ids = b"".join(starts), [7, 0, 9]

    def place(address: str) -> int:
        return geoip_module._place_in_block(block, ids, ipaddress.ip_address(address).packed)

    assert place("1.0.0.0") == 7 and place("1.0.0.255") == 7
    assert place("1.0.2.9") == 0  # an unknown range
    assert place("1.0.4.0") == 9 and place("9.9.9.9") == 9  # runs to the next block
    assert place("0.255.255.255") == 0  # before the block


def test_privacy_signals_opt_out() -> None:
    assert geoip_module.opted_out({"sec-gpc": "1"})
    assert geoip_module.opted_out({"dnt": "1"})
    assert not geoip_module.opted_out({"dnt": "0"})
    assert not geoip_module.opted_out({})


# --- import ------------------------------------------------------------------------------


def _csv(rows: list[str]) -> list[list[str]]:
    import csv

    return list(csv.reader(rows))


def test_ranges_merge_adjacent_rows_with_the_same_place() -> None:
    rows = _csv(
        [
            "0.0.0.0,0.255.255.255,ZZ,ZZ,,,0,0",
            "1.0.0.0,1.0.0.255,AS,IN,West Bengal,Kolkata,0,0",
            "1.0.1.0,1.0.1.255,AS,IN,West Bengal,Kolkata,0,0",
            "1.0.2.0,1.0.2.255,AS,IN,West Bengal,Durgapur,0,0",
            "::,::ffff,ZZ,ZZ,,,0,0",
            "2001:db8::,2001:db8::ffff,EU,DE,Berlin,Berlin,0,0",
        ]
    )
    ranges = list(geoip_module._ranges(iter(rows)))
    assert [(family, place) for family, _start, place in ranges] == [
        (4, None),
        (4, ("IN", "India", "West Bengal", "Kolkata")),
        (4, ("IN", "India", "West Bengal", "Durgapur")),
        (6, None),
        (6, ("DE", "Germany", "Berlin", "Berlin")),
    ]
    assert ranges[1][1] == ipaddress.ip_address("1.0.0.0").packed


def test_ranges_must_be_in_order() -> None:
    rows = _csv(["1.0.1.0,1.0.1.255,AS,IN,,,0,0", "1.0.0.0,1.0.0.255,AS,IN,,,0,0"])
    with pytest.raises(ValueError):
        list(geoip_module._ranges(iter(rows)))


class _FakeCursor:
    def __init__(self, store: dict) -> None:
        self.store = store

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        self.store.setdefault(sql.split()[2], []).extend(rows)


class _FakeConnection:
    def __init__(self) -> None:
        self.store: dict = {}
        self.statements: list[str] = []

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.store)

    def execute(self, sql: str, params: object = None) -> None:
        self.statements.append(" ".join(sql.split()))


def test_load_packs_ranges_into_blocks_and_numbers_places(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(geoip_module, "BLOCK_SIZE", 2)
    csv_gz = tmp_path / "sample.csv.gz"
    with gzip.open(csv_gz, "wt", encoding="utf-8") as handle:
        handle.write(
            "0.0.0.0,0.255.255.255,ZZ,ZZ,,,0,0\n"
            "1.0.0.0,1.0.0.255,AS,IN,West Bengal,Kolkata,0,0\n"
            "1.0.1.0,1.0.1.255,AS,AU,Queensland,Brisbane,0,0\n"
            "2.0.0.0,2.0.0.255,EU,FR,,,0,0\n"
        )
    connection = _FakeConnection()
    with maintenance_session():  # as in import_data
        ranges, places = geoip_module._load(connection, csv_gz)  # type: ignore[arg-type]
    assert (ranges, places) == (4, 3)
    assert connection.statements[:2] == [
        "DELETE FROM geo_ip_blocks WHERE family IN (4, 6)",
        "DELETE FROM geo_places WHERE id > 0",
    ]
    blocks = connection.store["geo_ip_blocks"]
    assert [(family, len(starts) // 4, ids) for family, _first, starts, ids in blocks] == [
        (4, 2, [0, 1]),
        (4, 2, [2, 3]),
    ]
    assert blocks[1][1] == ipaddress.ip_address("1.0.1.0").packed  # the block's first address
    assert connection.store["geo_places"] == [
        (1, "IN", "India", "West Bengal", "Kolkata"),
        (2, "AU", "Australia", "Queensland", "Brisbane"),
        (3, "FR", "France", None, None),
    ]


def test_download_tries_this_month_then_last() -> None:
    assert geoip_module._months(date(2026, 12, 1)) == ["2026-12", "2026-11"]
    assert geoip_module._months(date(2027, 1, 3)) == ["2027-01", "2026-12"]


def test_download_falls_back_to_last_month(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if "2026-12" in request.url.path:
            return httpx.Response(404)  # this month's file isn't out yet
        return httpx.Response(200, content=b"csv-bytes")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(geoip_module.httpx, "stream", client.stream)
    path, month = geoip_module.download(tmp_path, date(2026, 12, 2))
    assert month == "2026-11" and path.read_bytes() == b"csv-bytes"
    assert not (tmp_path / "dbip-city-lite-2026-12.csv.gz").exists()  # failed file removed
    assert geoip_module.DOWNLOAD_URL.startswith("https://")


def test_geo_and_location_sql_passes_the_guard() -> None:
    for column in visitors_module.LOCATION_COLUMNS:
        check_sql(f"ALTER TABLE site_visitors ADD COLUMN IF NOT EXISTS {column} TEXT", "maintenance")
    check_sql(
        "INSERT INTO site_visitors (visit_day, visitor_digest, country_code, country, region, city, "
        "place_status) VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (visit_day, visitor_digest) DO NOTHING",
        "request",
    )
    check_sql(
        "SELECT starts, place_ids FROM geo_ip_blocks WHERE family = %s AND first_ip <= %s "
        "ORDER BY first_ip DESC LIMIT 1",
        "request",
    )
    check_sql("SELECT country_code, country, region, city FROM geo_places WHERE id = %s", "request")
    check_sql(
        "INSERT INTO geo_ip_blocks (family, first_ip, starts, place_ids) VALUES (%s, %s, %s, %s)",
        "maintenance",
    )
    check_sql("DELETE FROM geo_ip_blocks WHERE family IN (4, 6)", "maintenance")


# --- recording a visit ---------------------------------------------------------------------


class _Recorder:
    def __init__(self) -> None:
        self.places: list[geoip_module.Location] = []

    def __call__(self, url: str, digest: str, day: date, place: geoip_module.Location) -> None:
        self.places.append(place)


def test_page_load_stores_the_place_never_the_address(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder()
    looked_up: list[str | None] = []
    kolkata = geoip_module.Location("IN", "India", "West Bengal", "Kolkata", "found")

    def fake_locate(address: str | None, database_url: str) -> geoip_module.Location:
        looked_up.append(address)
        return kolkata

    monkeypatch.setattr(main_module, "record_visit", recorder)
    monkeypatch.setattr(main_module, "locate", fake_locate)
    TestClient(main_module.app).get("/api/session", headers={"User-Agent": BROWSER})
    assert looked_up == ["testclient"]  # the client's address, only to look it up
    assert recorder.places == [kolkata]


@pytest.mark.parametrize("signal", [{"Sec-GPC": "1"}, {"DNT": "1"}])
def test_privacy_signal_skips_the_lookup(monkeypatch: pytest.MonkeyPatch, signal: dict) -> None:
    recorder = _Recorder()
    monkeypatch.setattr(main_module, "record_visit", recorder)
    monkeypatch.setattr(main_module, "locate", lambda *args: pytest.fail("looked up despite opt-out"))
    TestClient(main_module.app).get("/api/session", headers={"User-Agent": BROWSER, **signal})
    assert recorder.places == [geoip_module.OPTED_OUT]  # still counted, no place


# --- admin: top 10 places ----------------------------------------------------------------


def test_admin_shows_the_top_10_places_with_todays_date(monkeypatch: pytest.MonkeyPatch) -> None:
    places = [
        visitors_module.PlaceCount("IN", "India", "West Bengal", "Kolkata", total=31, today=4),
        visitors_module.PlaceCount("US", "United States", "California", None, total=5, today=0),
    ]
    monkeypatch.setattr(
        admin_module,
        "visitor_locations",
        lambda url, day: visitors_module.VisitorLocations(places, 3, 1, opted_out_total=2, opted_out_today=1),
    )
    monkeypatch.setattr(admin_module, "ist_today", lambda: DAY)
    payload = admin_module._locations_payload(Settings())
    assert payload["date"] == "18 Dec 2026" and payload["status"] == "ok"
    assert [place["label"] for place in payload["top"]] == [
        "Kolkata, West Bengal, India",
        "California, United States",
    ]
    html = admin_module._locations_html(payload)
    assert "Top 10 visitor locations" in html and "Today (18 Dec 2026)" in html
    assert "<td>1</td><td>Kolkata, West Bengal, India</td><td>4</td><td>31</td>" in html
    assert "Opted out (Global Privacy Control or Do Not Track): 1 today · 2 all time" in html
    credit = (  # the CC BY 4.0 attribution, as one exact link
        "<a href='https://db-ip.com' target='_blank' rel='noopener noreferrer'>"
        "IP Geolocation by DB-IP</a>"
    )
    assert credit in html
    assert visitors_module.TOP_LOCATIONS == 10


def test_admin_locations_survive_a_database_error() -> None:
    payload = admin_module._locations_payload(Settings())  # the test database is unreachable
    assert payload["status"] == "error"
    assert "Visitor locations unavailable" in admin_module._locations_html(payload)


def test_admin_js_builds_location_rows_without_html() -> None:
    source = (Path(__file__).resolve().parents[1] / "static" / "admin.js").read_text(encoding="utf-8")
    block = source.split("// Top 10 visitor locations", 1)[1].split("const refresh", 1)[0]
    assert "innerHTML" not in block and "textContent" in block


# --- 0.4 GB database refresh ---------------------------------------------------------------


def test_refresh_waits_for_the_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(refresh_module, "database_size", lambda url: 399_000_000)
    monkeypatch.setattr(refresh_module, "_prune", lambda *args: pytest.fail("pruned below the limit"))
    assert refresh_module.refresh_if_full("db", 400_000_000, 30) is None


def test_refresh_prunes_old_logs_compacts_and_records_it(monkeypatch: pytest.MonkeyPatch) -> None:
    sizes = iter([410_000_000, 120_000_000])
    compacted: list[list[str]] = []
    monkeypatch.setattr(refresh_module, "database_size", lambda url: next(sizes))
    monkeypatch.setattr(
        refresh_module, "_prune", lambda url, days: {"audit_events": 900, "chat_transcripts": 0}
    )
    monkeypatch.setattr(refresh_module, "_compact", lambda url, tables: compacted.append(tables))
    recorded: list[tuple] = []

    class Connection:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, sql: str, params: tuple) -> "Connection":
            recorded.append(params)
            return self

        def fetchone(self) -> tuple:
            return (datetime(2026, 12, 18, 9, 0, tzinfo=UTC),)

    monkeypatch.setattr(refresh_module.psycopg, "connect", lambda url: Connection())
    done = refresh_module.refresh_if_full("db", 400_000_000, 30)
    assert done is not None and done.rows_deleted == 900 and done.size_after == 120_000_000
    assert compacted == [["audit_events"]]  # only tables that lost rows
    assert recorded == [(410_000_000, 120_000_000, 30, 900, "audit_events 900")]


def test_refresh_never_prunes_counts_contacts_or_location_data() -> None:
    pruned = {table for table, _column in refresh_module.PRUNABLE}
    for kept in ("site_visitors", "link_clicks", "contact_messages", "certificates", "resume_chunks",
                 "geo_places", "geo_ip_blocks"):
        assert kept not in pruned
    assert set(refresh_module.PRUNE_STATEMENTS) == pruned
    for table, column in refresh_module.PRUNABLE:
        statement = refresh_module.PRUNE_STATEMENTS[table]
        assert statement == f"DELETE FROM {table} WHERE {column} < now() - %s * interval '1 day'"
        check_sql(statement, "maintenance")
        check_sql(f"VACUUM FULL {table}", "maintenance")
    with pytest.raises(PermissionError):
        check_sql("VACUUM FULL site_visitors", "maintenance")


def test_admin_notes_the_latest_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(admin_module, "database_size", lambda url: 120_000_000)
    monkeypatch.setattr(
        admin_module,
        "last_refresh",
        lambda url: refresh_module.Refresh(
            datetime(2026, 12, 18, 3, 30, tzinfo=UTC), 410_000_000, 120_000_000, 30, 900, "audit_events 900"
        ),
    )
    note = admin_module._db_refresh_note(Settings())
    assert "Database size: 0.12 GB" in note and "at 0.40 GB" in note
    assert "Database refreshed on 18 Dec 2026, 09:00 AM IST" in note
    assert "it had reached 0.41 GB and is now 0.12 GB" in note
    assert "Removed 900 rows older than 30 days (audit_events 900)" in note


# --- Excel download ------------------------------------------------------------------------


def test_report_sql_passes_the_guard() -> None:
    for _title, _header, sql, _uses_today in export_module.QUERIES:
        check_sql(" ".join(sql.split()), "request")


def test_excel_text_is_never_a_formula() -> None:
    assert export_module._cell("=HYPERLINK(\"http://x\")") == "'=HYPERLINK(\"http://x\")"
    assert export_module._cell("+1") == "'+1" and export_module._cell("@SUM") == "'@SUM"
    assert export_module._cell("Kolkata") == "Kolkata" and export_module._cell(5) == 5


def test_reports_download_needs_admin_and_is_a_workbook(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_build(url: str, today: date) -> bytes:
        from openpyxl import Workbook

        book = Workbook()
        export_module._add_sheet(book, "Answer feedback", ("Comment",), [("=1+1",)])
        buffer = io.BytesIO()
        book.save(buffer)
        return buffer.getvalue()

    monkeypatch.setattr(admin_module, "_admin_enabled", lambda settings: True)
    monkeypatch.setattr(admin_module, "build_reports_workbook", fake_build)
    client = TestClient(main_module.app)
    assert client.get("/admin/reports.xlsx").status_code == 403
    monkeypatch.setattr(admin_module, "admin_principal", lambda request: _admin())
    response = client.get("/admin/reports.xlsx")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"].startswith(admin_module.XLSX_TYPE)
    assert "attachment" in response.headers["content-disposition"]
    sheet = load_workbook(io.BytesIO(response.content))["Answer feedback"]
    assert sheet["A2"].value == "'=1+1" and sheet["A2"].data_type == "s"


def test_dashboard_links_the_excel_download(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(admin_module, "stats_payload", lambda settings, principal: {
        "calls": None,
        "visitors": {"status": "error", "total": None, "today": None, "since": "12 Dec 2026"},
        "locations": admin_module._locations_payload(Settings()),
        "downloads": {"status": "error", "total": None, "today": None, "sources": []},
        "clicks": {"status": "error", "total": None, "today": None, "links": []},
    })
    html = admin_module._stats_section(Settings(), _admin())
    assert "href='/admin/reports.xlsx'" in html and "Download all reports (Excel)" in html
