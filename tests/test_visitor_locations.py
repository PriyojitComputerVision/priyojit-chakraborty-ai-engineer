"""Visitor locations (DB-IP city data imported into Postgres, packed in
blocks), the 0.4 GB database refresh, and the admin's Excel download of every
report."""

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


# --- lookup
# -----------------------------------------------------------------------------


def test_local_private_and_invalid_addresses_are_unknown() -> None:
    for address in (
        "127.0.0.1",
        "10.0.0.5",
        "192.168.1.2",
        "::1",
        "testclient",
        "",
        None,
    ):
        assert (
            geoip_module.locate(address, "postgresql://127.0.0.1:1/unused")
            == geoip_module.UNKNOWN
        )


def test_no_database_or_a_database_error_means_unknown() -> None:
    assert geoip_module.locate("8.8.8.8", NO_DATABASE) == geoip_module.UNKNOWN
    assert (
        geoip_module.locate("8.8.8.8", "postgresql://127.0.0.1:1/unused")
        == geoip_module.UNKNOWN
    )


def test_binary_search_inside_a_packed_block() -> None:
    starts = [
        ipaddress.ip_address(a).packed
        for a in ("1.0.0.0", "1.0.1.0", "1.0.4.0")
    ]
    block, ids = b"".join(starts), [7, 0, 9]

    def place(address: str) -> int:
        return geoip_module._place_in_block(
            block, ids, ipaddress.ip_address(address).packed
        )

    assert place("1.0.0.0") == 7 and place("1.0.0.255") == 7
    assert place("1.0.2.9") == 0  # an unknown range
    assert (
        place("1.0.4.0") == 9 and place("9.9.9.9") == 9
    )  # runs to the next block
    assert place("0.255.255.255") == 0  # before the block


def test_privacy_signals_opt_out() -> None:
    assert geoip_module.opted_out({"sec-gpc": "1"})
    assert geoip_module.opted_out({"dnt": "1"})
    assert not geoip_module.opted_out({"dnt": "0"})
    assert not geoip_module.opted_out({})


# --- import
# -----------------------------------------------------------------------------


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
    rows = _csv(
        ["1.0.1.0,1.0.1.255,AS,IN,,,0,0", "1.0.0.0,1.0.0.255,AS,IN,,,0,0"]
    )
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
        ranges, places = geoip_module._load(
            connection,  # type: ignore[arg-type]
            csv_gz,
        )
    assert (ranges, places) == (4, 3)
    assert connection.statements[:2] == [
        "DELETE FROM geo_ip_blocks WHERE family IN (4, 6)",
        "DELETE FROM geo_places WHERE id > 0",
    ]
    blocks = connection.store["geo_ip_blocks"]
    assert [
        (family, len(starts) // 4, ids)
        for family, _first, starts, ids in blocks
    ] == [
        (4, 2, [0, 1]),
        (4, 2, [2, 3]),
    ]
    assert (
        blocks[1][1] == ipaddress.ip_address("1.0.1.0").packed
    )  # the block's first address
    assert connection.store["geo_places"] == [
        (1, "IN", "India", "West Bengal", "Kolkata"),
        (2, "AU", "Australia", "Queensland", "Brisbane"),
        (3, "FR", "France", None, None),
    ]


def test_download_tries_this_month_then_last() -> None:
    assert geoip_module._months(date(2026, 12, 1)) == ["2026-12", "2026-11"]
    assert geoip_module._months(date(2027, 1, 3)) == ["2027-01", "2026-12"]


def test_download_falls_back_to_last_month(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if "2026-12" in request.url.path:
            return httpx.Response(404)  # this month's file isn't out yet
        return httpx.Response(200, content=b"csv-bytes")

    path, month = geoip_module.download(
        tmp_path, date(2026, 12, 2), transport=httpx.MockTransport(handler)
    )
    assert month == "2026-11" and path.read_bytes() == b"csv-bytes"
    assert not (
        tmp_path / "dbip-city-lite-2026-12.csv.gz"
    ).exists()  # failed file removed
    assert geoip_module.DOWNLOAD_URL.startswith("https://download.db-ip.com/")


def _download_with(
    tmp_path: Path, handler: object, max_bytes: int = 1_000
) -> object:
    import httpx

    return geoip_module.download(
        tmp_path,
        date(2026, 12, 2),
        max_bytes=max_bytes,
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.parametrize(
    "location",
    [
        "http://download.db-ip.com/free/x.csv.gz",  # downgraded to plain http
        "https://evil.example/x.csv.gz",  # another host
        "https://download.db-ip.com.evil.example/x.csv.gz",  # look-alike host
    ],
)
def test_download_refuses_redirects_off_the_allowed_https_host(
    tmp_path: Path, location: str
) -> None:
    import httpx

    fetched: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        if (
            request.url.host == "download.db-ip.com"
            and request.url.scheme == "https"
        ):
            return httpx.Response(302, headers={"location": location})
        return httpx.Response(200, content=b"attacker data")

    with pytest.raises(RuntimeError, match="Could not download"):
        _download_with(tmp_path, handler)
    assert all(
        url.startswith("https://download.db-ip.com/") for url in fetched
    )  # never left
    assert list(tmp_path.iterdir()) == []  # nothing kept


def test_download_follows_a_redirect_on_the_same_host(tmp_path: Path) -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/free/"):
            return httpx.Response(
                302,
                headers={"location": "https://download.db-ip.com/mirror/f.gz"},
            )
        return httpx.Response(200, content=b"ok")

    path, _month = _download_with(tmp_path, handler)
    assert path.read_bytes() == b"ok"


@pytest.mark.parametrize("declare_length", [True, False])
def test_download_stops_past_the_size_limit(
    tmp_path: Path, declare_length: bool
) -> None:
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        if declare_length:
            return httpx.Response(
                200, content=b"x" * 5_000
            )  # Content-Length: 5000
        return httpx.Response(
            200, stream=httpx.ByteStream(b"x" * 5_000), headers={}
        )

    with pytest.raises(RuntimeError, match="Could not download"):
        _download_with(tmp_path, handler, max_bytes=1_000)
    assert list(tmp_path.iterdir()) == []  # the partial file is removed


def test_geo_and_location_sql_passes_the_guard() -> None:
    for column in visitors_module.LOCATION_COLUMNS:
        check_sql(
            f"ALTER TABLE site_visitors ADD COLUMN IF NOT EXISTS {column} "
            "TEXT",
            "maintenance",
        )
    check_sql(
        "INSERT INTO site_visitors (visit_day, visitor_digest, "
        "country_code, country, region, city, "
        "place_status) VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (visit_day, visitor_digest) DO NOTHING",
        "request",
    )
    check_sql(
        "SELECT starts, place_ids FROM geo_ip_blocks WHERE family = %s AND "
        "first_ip <= %s ORDER BY first_ip DESC LIMIT 1",
        "request",
    )
    check_sql(
        "SELECT country_code, country, region, city FROM geo_places WHERE "
        "id = %s",
        "request",
    )
    check_sql(
        "INSERT INTO geo_ip_blocks (family, first_ip, starts, place_ids) "
        "VALUES (%s, %s, %s, %s)",
        "maintenance",
    )
    check_sql(
        "DELETE FROM geo_ip_blocks WHERE family IN (4, 6)", "maintenance"
    )


# --- recording a visit
# ---------------------------------------------------------------------


class _Recorder:
    def __init__(self) -> None:
        self.places: list[geoip_module.Location] = []

    def __call__(
        self, url: str, digest: str, day: date, place: geoip_module.Location
    ) -> None:
        self.places.append(place)


def test_page_load_stores_the_place_never_the_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder()
    looked_up: list[str | None] = []
    kolkata = geoip_module.Location(
        "IN", "India", "West Bengal", "Kolkata", "found"
    )

    def fake_locate(
        address: str | None, database_url: str
    ) -> geoip_module.Location:
        looked_up.append(address)
        return kolkata

    monkeypatch.setattr(main_module, "record_visit", recorder)
    monkeypatch.setattr(main_module, "locate", fake_locate)
    TestClient(main_module.app).get(
        "/api/session", headers={"User-Agent": BROWSER}
    )
    assert looked_up == [
        "testclient"
    ]  # the client's address, only to look it up
    assert recorder.places == [kolkata]


@pytest.mark.parametrize("signal", [{"Sec-GPC": "1"}, {"DNT": "1"}])
def test_privacy_signal_skips_the_lookup(
    monkeypatch: pytest.MonkeyPatch, signal: dict
) -> None:
    recorder = _Recorder()
    monkeypatch.setattr(main_module, "record_visit", recorder)
    monkeypatch.setattr(
        main_module,
        "locate",
        lambda *args: pytest.fail("looked up despite opt-out"),
    )
    TestClient(main_module.app).get(
        "/api/session", headers={"User-Agent": BROWSER, **signal}
    )
    assert recorder.places == [
        geoip_module.OPTED_OUT
    ]  # still counted, no place


# --- admin: top 10 places
# ----------------------------------------------------------------


def test_admin_shows_the_top_10_places_with_todays_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    places = [
        visitors_module.PlaceCount(
            "IN", "India", "West Bengal", "Kolkata", total=31, today=4
        ),
        visitors_module.PlaceCount(
            "US", "United States", "California", None, total=5, today=0
        ),
    ]
    monkeypatch.setattr(
        admin_module,
        "visitor_locations",
        lambda url, day, limit=10: visitors_module.VisitorLocations(
            places, 3, 1, opted_out_total=2, opted_out_today=1
        ),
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
    assert (
        "<td>1</td><td>Kolkata, West Bengal, India</td><td>4</td><td>31</td>"
        in html
    )
    assert (
        "Opted out (Global Privacy Control or Do Not Track): 1 today · 2 "
        "all time" in html
    )
    credit = (  # the CC BY 4.0 attribution, as one exact link
        "<a href='https://db-ip.com' target='_blank' rel='noopener "
        "noreferrer'>IP Geolocation by DB-IP</a>"
    )
    assert credit in html
    assert visitors_module.TOP_LOCATIONS == 10


def test_admin_locations_survive_a_database_error() -> None:
    payload = admin_module._locations_payload(
        Settings()
    )  # the test database is unreachable
    assert payload["status"] == "error"
    assert "Visitor locations unavailable" in admin_module._locations_html(
        payload
    )


def test_admin_js_builds_location_rows_without_html() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "static" / "admin.js"
    ).read_text(encoding="utf-8")
    block = source.split("// Top 10 visitor locations", 1)[1].split(
        "const refresh", 1
    )[0]
    assert "innerHTML" not in block and "textContent" in block


# --- 0.4 GB database refresh
# ---------------------------------------------------------------


def test_refresh_waits_for_the_size_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        refresh_module, "database_size", lambda url: 399_000_000
    )
    monkeypatch.setattr(
        refresh_module,
        "_prune",
        lambda *args: pytest.fail("pruned below the limit"),
    )
    assert refresh_module.refresh_if_full("db", 400_000_000, 30) is None


def test_refresh_prunes_old_logs_compacts_and_records_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes = iter([410_000_000, 120_000_000])
    compacted: list[list[str]] = []
    monkeypatch.setattr(
        refresh_module, "database_size", lambda url: next(sizes)
    )
    monkeypatch.setattr(
        refresh_module,
        "_prune",
        lambda url, days: {"audit_events": 900, "chat_transcripts": 0},
    )
    monkeypatch.setattr(
        refresh_module,
        "_compact",
        lambda url, tables: compacted.append(tables),
    )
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

    monkeypatch.setattr(
        refresh_module.psycopg, "connect", lambda url: Connection()
    )
    done = refresh_module.refresh_if_full("db", 400_000_000, 30)
    assert (
        done is not None
        and done.rows_deleted == 900
        and done.size_after == 120_000_000
    )
    assert compacted == [["audit_events"]]  # only tables that lost rows
    assert recorded == [
        (410_000_000, 120_000_000, 30, 900, "audit_events 900", "automatic")
    ]


def test_refresh_never_prunes_counts_contacts_or_location_data() -> None:
    pruned = {table for table, _column in refresh_module.PRUNABLE}
    for kept in (
        "site_visitors",
        "link_clicks",
        "contact_messages",
        "certificates",
        "resume_chunks",
        "geo_places",
        "geo_ip_blocks",
    ):
        assert kept not in pruned
    assert set(refresh_module.PRUNE_STATEMENTS) == pruned
    for table, column in refresh_module.PRUNABLE:
        statement = refresh_module.PRUNE_STATEMENTS[table]
        assert (
            statement
            == f"DELETE FROM {table} WHERE {column} < now() - %s * interval "
            "'1 day'"
        )
        check_sql(statement, "maintenance")
        check_sql(f"VACUUM FULL {table}", "maintenance")
    with pytest.raises(PermissionError):
        check_sql("VACUUM FULL site_visitors", "maintenance")


def test_admin_notes_the_latest_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin_module, "database_size", lambda url: 120_000_000)
    monkeypatch.setattr(
        admin_module,
        "last_refresh",
        lambda url: refresh_module.Refresh(
            datetime(2026, 12, 18, 3, 30, tzinfo=UTC),
            410_000_000,
            120_000_000,
            30,
            900,
            "audit_events 900",
        ),
    )
    note = admin_module._db_refresh_note(Settings())
    assert "Database size: 0.12 GB" in note and "at 0.40 GB" in note
    assert (
        "Database refreshed automatically on 18 Dec 2026, 09:00 AM IST" in note
    )
    assert "it had reached 0.41 GB and is now 0.12 GB" in note
    assert "Removed 900 rows older than 30 days (audit_events 900)" in note


# --- Excel download
# ------------------------------------------------------------------------


def test_report_sql_passes_the_guard() -> None:
    for _title, _header, sql, _uses_today in export_module.QUERIES:
        check_sql(" ".join(sql.split()), "request")


def test_excel_text_is_never_a_formula() -> None:
    assert (
        export_module._cell('=HYPERLINK("http://x")')
        == '\'=HYPERLINK("http://x")'
    )
    assert (
        export_module._cell("+1") == "'+1"
        and export_module._cell("@SUM") == "'@SUM"
    )
    assert (
        export_module._cell("Kolkata") == "Kolkata"
        and export_module._cell(5) == 5
    )


def test_reports_download_needs_admin_and_is_a_workbook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_build(url: str, today: date) -> bytes:
        from openpyxl import Workbook

        book = Workbook()
        export_module._add_sheet(
            book, "Answer feedback", ("Comment",), [("=1+1",)]
        )
        buffer = io.BytesIO()
        book.save(buffer)
        return buffer.getvalue()

    monkeypatch.setattr(admin_module, "_admin_enabled", lambda settings: True)
    monkeypatch.setattr(admin_module, "build_reports_workbook", fake_build)
    client = TestClient(main_module.app)
    assert client.get("/admin/reports.xlsx").status_code == 403
    monkeypatch.setattr(
        admin_module, "admin_principal", lambda request: _admin()
    )
    response = client.get("/admin/reports.xlsx")
    assert (
        response.status_code == 200
        and response.headers["cache-control"] == "no-store"
    )
    assert response.headers["content-type"].startswith(admin_module.XLSX_TYPE)
    assert response.headers["content-disposition"].startswith(
        'attachment; filename="report_20'
    )
    assert response.headers["content-disposition"].endswith('_IST.xlsx"')
    sheet = load_workbook(io.BytesIO(response.content))["Answer feedback"]
    assert sheet["A2"].value == "'=1+1" and sheet["A2"].data_type == "s"


def test_dashboard_links_the_excel_download(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        admin_module,
        "stats_payload",
        lambda settings, principal: {
            "calls": None,
            "visitors": {
                "status": "error",
                "total": None,
                "today": None,
                "since": "12 Dec 2026",
            },
            "locations": admin_module._locations_payload(Settings()),
            "downloads": {
                "status": "error",
                "total": None,
                "today": None,
                "sources": [],
            },
            "clicks": {
                "status": "error",
                "total": None,
                "today": None,
                "links": [],
            },
        },
    )
    html = admin_module._stats_section(Settings(), _admin())
    assert (
        "href='/admin/reports.xlsx'" in html
        and "Download all reports (Excel)" in html
    )


# --- filling in a place that was missing
# ------------------------------------------------


def test_a_reload_may_retry_a_missing_place_a_few_times() -> None:
    session: dict = {}
    first = visitors_module.visit_to_record(session, BROWSER, DAY)
    assert (
        first and visitors_module.place_retry({}, BROWSER, DAY) is None
    )  # not counted yet
    tries = [
        visitors_module.place_retry(session, BROWSER, DAY) for _ in range(5)
    ]
    assert tries == [first] * visitors_module.PLACE_RETRIES + [None] * (
        5 - visitors_module.PLACE_RETRIES
    )
    assert visitors_module.place_retry(session, "Googlebot/2.1", DAY) is None
    assert (
        visitors_module.place_retry(session, BROWSER, date(2026, 12, 19))
        is None
    )  # a new day counts afresh


def test_only_an_empty_or_unknown_place_is_filled_in() -> None:
    sql = next(
        c
        for c in visitors_module.record_visit.__code__.co_consts
        if "INSERT" in str(c)
    )
    insert = " ".join(sql.split())
    assert "DO UPDATE SET" in insert
    assert (
        "WHERE (site_visitors.place_status IS NULL OR "
        "site_visitors.place_status = 'unknown')" in insert
    )
    assert (
        "AND EXCLUDED.place_status <> 'unknown'" in insert
    )  # a found place or an opt-out, never "unknown"
    check_sql(insert, "request")
    check_sql(
        "SELECT place_status FROM site_visitors WHERE visit_day = %s AND "
        "visitor_digest = %s",
        "request",
    )


def test_a_reload_fills_in_a_missing_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _Recorder()
    kolkata = geoip_module.Location(
        "IN", "India", "West Bengal", "Kolkata", "found"
    )
    needs: list[bool] = [True]
    monkeypatch.setattr(main_module, "record_visit", recorder)
    monkeypatch.setattr(main_module, "locate", lambda address, url: kolkata)
    monkeypatch.setattr(
        main_module, "visit_needs_place", lambda url, digest, day: needs[0]
    )
    client = TestClient(main_module.app)
    client.get("/api/session", headers={"User-Agent": BROWSER})  # counted
    client.get(
        "/api/session", headers={"User-Agent": BROWSER}
    )  # place still missing: filled
    needs[0] = False
    client.get(
        "/api/session", headers={"User-Agent": BROWSER}
    )  # place known: nothing written
    assert recorder.places == [kolkata, kolkata]


# --- admin refresh buttons, grants, settings and the report file name
# -------------------


def _stale_admin() -> Principal:
    admin = _admin()
    return Principal(
        subject=admin.subject,
        roles=admin.roles,
        attributes={
            **admin.attributes,
            "login_at": str(time.time() - 9 * 3600),
        },
    )


def test_each_new_admin_action_has_its_own_rbac_abac_grant() -> None:
    from app.access_control import ADMIN_POLICIES, VISITOR, is_authorized
    from app.admin import ADMIN_RESOURCE

    for action in (
        "admin:refresh_database",
        "admin:refresh_ip_data",
        "admin:export_reports",
    ):
        assert action in ADMIN_POLICIES
        assert is_authorized(
            _admin(), action, ADMIN_RESOURCE
        )  # admin role, fresh login
        assert not is_authorized(
            _stale_admin(), action, ADMIN_RESOURCE
        )  # ABAC: login too old
        assert not is_authorized(
            VISITOR, action, ADMIN_RESOURCE
        )  # RBAC: not an admin
    assert "admin:view_llm_usage" in admin_module.REPORT_GRANTS
    assert "admin:read_feedback" in admin_module.REPORT_GRANTS


def test_maintenance_block_shows_status_and_buttons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin_module, "database_size", lambda url: 120_000_000)
    monkeypatch.setattr(admin_module, "last_refresh", lambda url: None)
    monkeypatch.setattr(
        admin_module,
        "import_ip_status",
        lambda url: (
            "2026-12",
            datetime(2026, 12, 18, 6, 0, tzinfo=UTC),
            7_007_885,
            196_516,
        ),
    )
    html = admin_module._maintenance_section(Settings(), _admin(), "token")
    assert (
        "<div id='maintenance' data-refresh>" in html
    )  # refreshed live by /admin/live
    assert (
        "IP location data: 2026-12 (7,007,885 ranges, 196,516 places)" in html
    )
    assert "action='/admin/db-refresh' data-confirm=" in html
    assert "action='/admin/ip-data-refresh' data-confirm=" in html
    assert html.count("name='csrf' value='token'") == 2
    no_buttons = admin_module._maintenance_section(
        Settings(), _stale_admin(), "token"
    )
    assert "<form" not in no_buttons and "Database size" in no_buttons


def test_running_jobs_disable_their_buttons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(admin_module, "database_size", lambda url: 1)
    monkeypatch.setattr(admin_module, "last_refresh", lambda url: None)
    monkeypatch.setattr(admin_module, "import_ip_status", lambda url: None)
    monkeypatch.setattr(admin_module, "refresh_running", lambda: True)
    monkeypatch.setattr(admin_module, "ip_import_running", lambda: True)
    html = admin_module._maintenance_section(Settings(), _admin(), "t")
    assert "Refreshing the database now" in html and "Importing now" in html
    assert html.count(" disabled>") == 2


def test_live_refresh_includes_the_maintenance_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        admin_module,
        "_maintenance_section",
        lambda s, p, c: "<div id='maintenance'></div>",
    )
    for name in ("_resume_section", "_certificates_section"):
        monkeypatch.setattr(admin_module, name, lambda s, c: "")
    monkeypatch.setattr(admin_module, "_messages_section", lambda s, p: "")
    monkeypatch.setattr(admin_module, "_feedback_section", lambda s: "")
    monkeypatch.setattr(admin_module, "_tracing_section", lambda: "")
    assert "maintenance" in admin_module.live_sections(
        Settings(), _admin(), "t"
    )


@pytest.mark.parametrize(
    ("path", "starter"),
    [
        ("/admin/db-refresh", "start_admin_refresh"),
        ("/admin/ip-data-refresh", "start_admin_ip_import"),
    ],
)
def test_refresh_buttons_need_csrf_and_their_grant(
    monkeypatch: pytest.MonkeyPatch, path: str, starter: str
) -> None:
    started: list[object] = []
    monkeypatch.setattr(admin_module, "_admin_enabled", lambda settings: True)
    monkeypatch.setattr(
        admin_module, starter, lambda *args: started.append(args) or True
    )
    client = TestClient(main_module.app, follow_redirects=False)
    assert (
        client.post(path, data={"csrf": "forged"}).status_code == 403
    )  # no CSRF token
    monkeypatch.setattr(
        admin_module, "_check_csrf", lambda request, token: None
    )
    monkeypatch.setattr(
        admin_module, "admin_principal", lambda request: _stale_admin()
    )
    assert (
        client.post(path, data={"csrf": "x"}).status_code == 403
    )  # ABAC: stale login
    monkeypatch.setattr(
        admin_module, "admin_principal", lambda request: _admin()
    )
    response = client.post(path, data={"csrf": "x"})
    assert (
        response.status_code == 303
        and response.headers["location"] == "/admin#stats"
    )
    assert len(started) == 1


def test_report_file_is_named_by_ist_date_and_time() -> None:
    made = datetime(2026, 12, 18, 11, 35, 9, tzinfo=UTC)  # 17:05:09 IST
    assert (
        admin_module.report_filename(made)
        == "report_2026-12-18_17-05-09_IST.xlsx"
    )


def test_admin_refresh_and_size_watch_never_overlap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        refresh_module,
        "database_size",
        lambda url: pytest.fail("ran during a refresh"),
    )
    assert refresh_module._refresh_lock.acquire(blocking=False)
    try:
        assert refresh_module.refresh_running()
        assert refresh_module.refresh_if_full("db", 1, 30) is None
        assert refresh_module.start_admin_refresh("db", 30) is False
    finally:
        refresh_module._refresh_lock.release()


def test_ip_import_runs_once_at_a_time_and_reports_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing(url: str, **kwargs: object) -> bool:
        raise RuntimeError("download failed for https://example.invalid/x")

    monkeypatch.setattr(geoip_module, "refresh", failing)
    assert geoip_module._guarded_refresh(Settings(), force=True) is False
    error = geoip_module.last_import_error()
    assert (
        error == "The IP location import failed (RuntimeError)."
    )  # no URL or address
    assert geoip_module._import_lock.acquire(blocking=False)
    try:
        assert geoip_module.start_admin_import(Settings()) is False
        assert geoip_module._guarded_refresh(Settings(), force=False) is False
    finally:
        geoip_module._import_lock.release()


def test_location_settings_come_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VISITOR_TOP_LOCATIONS", "5")
    monkeypatch.setenv("VISITOR_PLACE_RETRIES", "1")
    monkeypatch.setenv("GEOIP_REFRESH_AFTER_DAYS", "40")
    monkeypatch.setenv("GEOIP_CHECK_HOURS", "12")
    monkeypatch.setenv("DB_REFRESH_CHECK_HOURS", "3")
    settings = Settings()
    assert (
        settings.visitor_top_locations,
        settings.visitor_place_retries,
    ) == (5, 1)
    assert (settings.geoip_refresh_after_days, settings.geoip_check_hours) == (
        40,
        12,
    )
    assert settings.db_refresh_check_hours == 3
    assert (
        Settings().geoip_download_url == geoip_module.DOWNLOAD_URL
    )  # same default
    session: dict = {}
    visitors_module.visit_to_record(session, BROWSER, DAY)
    assert visitors_module.place_retry(session, BROWSER, DAY, 1)
    assert visitors_module.place_retry(session, BROWSER, DAY, 1) is None


@pytest.mark.parametrize(
    "url",
    [
        # Not https.
        "http://download.db-ip.com/free/dbip-city-lite-{month}.csv.gz",
        "https://download.db-ip.com/free/dbip-city-lite.csv.gz",  # no {month}
        # Unknown placeholder.
        "https://download.db-ip.com/{month}/{other}.csv.gz",
        "file:///etc/{month}",
        # Not the allowed host.
        "https://evil.example/dbip-city-lite-{month}.csv.gz",
        # Look-alike host.
        "https://download.db-ip.com.evil.example/{month}.csv.gz",
        # Credentials in the URL.
        "https://user@download.db-ip.com/{month}.csv.gz",
        "https://download.db-ip.com:8443/{month}.csv.gz",  # another port
    ],
)
def test_geoip_download_url_must_be_https_with_month(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    from pydantic import ValidationError

    monkeypatch.setenv("GEOIP_DOWNLOAD_URL", url)
    with pytest.raises(ValidationError):
        Settings()


def test_admin_js_confirms_maintenance_buttons() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "static" / "admin.js"
    ).read_text(encoding="utf-8")
    assert (
        "form.dataset.confirm" in source
        and "window.confirm(question)" in source
    )
