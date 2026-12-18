"""OpenRouter request counts survive restarts and reset at 00:00 UTC."""

from datetime import date
from typing import Any, Self

import psycopg
import pytest

from app import key_pool, usage_store
from app.key_pool import KeyPool
from app.usage_store import PendingUsage, UsageStore, key_digest

DAY = date(2026, 12, 11)


class MemoryStore(UsageStore):
    """The table's semantics without PostgreSQL: additive, floored counts."""

    def __init__(self) -> None:
        super().__init__("postgresql://unused")
        self.rows: dict[tuple[date, str], int] = {}
        self.fail = False
        self.writes = 0

    def load(self, day: date) -> dict[str, int]:
        if self.fail:
            raise psycopg.OperationalError("down")
        return {
            digest: used
            for (row_day, digest), used in self.rows.items()
            if row_day == day
        }

    def add(self, pending: list[PendingUsage]) -> dict[tuple[date, str], int]:
        if self.fail:
            raise psycopg.OperationalError("down")
        self.writes += 1
        for item in pending:
            current = self.rows.get((item.day, item.digest))
            new = (
                max(item.delta, item.floor)
                if current is None
                else max(current + item.delta, item.floor)
            )
            self.rows[(item.day, item.digest)] = new
        return {
            (item.day, item.digest): self.rows[(item.day, item.digest)]
            for item in pending
        }


@pytest.fixture
def today(monkeypatch: pytest.MonkeyPatch) -> list[date]:
    current = [DAY]
    monkeypatch.setattr(key_pool, "_utc_today", lambda: current[0])
    return current


def _pool(store: UsageStore) -> KeyPool:
    # Background writes wait long enough that the test's own flush() decides
    # when counts are written (no race with the writer thread).
    pool = KeyPool(
        ["key-a", "key-b"],
        50,
        fetch_status=None,
        store=store,
        flush_delay_seconds=30,
    )
    pool.load_persisted()
    return pool


def _used(pool: KeyPool) -> int:
    return pool.usage().used


def test_counts_survive_a_restart(today: list[date]) -> None:
    store = MemoryStore()
    first = _pool(store)
    for _ in range(7):
        first.acquire()
    first.flush()
    restarted = _pool(
        store
    )  # a new deployment: a fresh process, same database
    assert _used(restarted) == 7
    restarted.acquire()
    restarted.flush()
    assert _used(_pool(store)) == 8


def test_a_new_utc_day_starts_from_zero(today: list[date]) -> None:
    store = MemoryStore()
    pool = _pool(store)
    for _ in range(5):
        pool.acquire()
    pool.flush()
    today[0] = date(2026, 12, 12)  # 00:00 UTC
    assert _used(pool) == 0
    assert _used(_pool(store)) == 0
    pool.acquire()
    pool.flush()
    assert (
        store.rows[(date(2026, 12, 12), key_digest("key-a"))]
        + store.rows.get((date(2026, 12, 12), key_digest("key-b")), 0)
        == 1
    )
    assert (
        sum(v for (d, _), v in store.rows.items() if d == DAY) == 5
    )  # yesterday kept


def test_requests_counted_before_the_first_load_are_not_lost(
    today: list[date],
) -> None:
    store = MemoryStore()
    old = _pool(store)
    for _ in range(4):
        old.acquire()
    old.flush()
    new = KeyPool(
        ["key-a", "key-b"],
        50,
        fetch_status=None,
        store=store,
        flush_delay_seconds=30,
    )
    new.acquire()  # a request before the stored counts were read
    new.load_persisted()
    assert _used(new) == 5
    new.flush()
    assert _used(_pool(store)) == 5


def test_used_up_keys_stay_used_up_after_a_restart(today: list[date]) -> None:
    store = MemoryStore()
    pool = _pool(store)
    pool.acquire()
    pool.mark_all_exhausted()  # OpenRouter's daily-limit 429 on every key
    pool.flush()
    restarted = _pool(store)
    assert restarted.usage().remaining == 0


def test_two_instances_add_up(today: list[date]) -> None:
    store = MemoryStore()
    one, two = _pool(store), _pool(store)
    for _ in range(3):
        one.acquire()
    for _ in range(2):
        two.acquire()
    one.flush()
    two.flush()
    assert _used(_pool(store)) == 5
    assert _used(two) == 5  # took the stored total back


def test_a_database_outage_never_breaks_requests(today: list[date]) -> None:
    store = MemoryStore()
    pool = _pool(store)
    store.fail = True
    pool.acquire()
    pool.acquire()
    pool.flush()  # fails quietly; counts are kept for the next write
    assert _used(pool) == 2
    store.fail = False
    pool.flush()
    assert _used(_pool(store)) == 2


def test_only_key_digests_are_stored(today: list[date]) -> None:
    store = MemoryStore()
    pool = _pool(store)
    pool.acquire()
    pool.flush()
    digests = {digest for _, digest in store.rows}
    assert digests <= {key_digest("key-a"), key_digest("key-b")}
    assert not any("key-" in digest for digest in digests)


def test_writes_are_batched_in_the_background(today: list[date]) -> None:
    store = MemoryStore()
    pool = KeyPool(
        ["key-a"], 50, fetch_status=None, store=store, flush_delay_seconds=0.2
    )
    for _ in range(3):
        pool.acquire()
    import time

    for _ in range(50):
        if store.rows:
            break
        time.sleep(0.05)
    assert store.rows == {(DAY, key_digest("key-a")): 3}
    assert store.writes == 1


def test_enable_persistence_attaches_to_new_and_existing_pools(
    today: list[date],
) -> None:
    store = MemoryStore()
    store.rows[(DAY, key_digest("key-x"))] = 9
    existing = key_pool.get_key_pool(["key-x"], 50, sync=False)
    key_pool.enable_persistence(store)
    assert existing.usage().used == 9
    later = key_pool.get_key_pool(["key-x", "key-y"], 50, sync=False)
    later.load_persisted()
    assert later.usage().used == 9


class FakeConnection:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> "FakeConnection":
        self.log.append(" ".join(sql.split()))
        return self

    def fetchall(self) -> list[tuple[str, int]]:
        return [("abc", 4)]

    def fetchone(self) -> tuple[int]:
        return (6,)


def test_store_sql_passes_the_sql_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log: list[str] = []
    monkeypatch.setattr(
        usage_store.psycopg, "connect", lambda _url: FakeConnection(log)
    )
    store = UsageStore("postgresql://example")
    store.ensure_table()
    assert store.load(DAY) == {"abc": 4}
    assert store.add([PendingUsage(DAY, "abc", 2, 0, 50)]) == {(DAY, "abc"): 6}
    assert any(
        sql.startswith("CREATE TABLE IF NOT EXISTS openrouter_key_usage")
        for sql in log
    )
    assert any("ON CONFLICT (usage_day, key_digest)" in sql for sql in log)
