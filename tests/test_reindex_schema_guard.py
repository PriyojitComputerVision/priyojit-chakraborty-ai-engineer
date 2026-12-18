"""The whole re-index schema setup must pass the SQL guard.

After CREATE EXTENSION was allowed, re-indexing failed at the next statements:
the pg_attribute lookup of the vector column's size ("Access to
non-application tables: ['pg_attribute']"), DROP INDEX (index names were read
as tables) and CREATE INDEX (the operator class halfvec_cosine_ops was read as
a table). These tests replay initialize_database through the real guard, with
no database, on both paths (old fixed-size column and current column).
"""

import types

import pytest

from app import database
from app.sql_guard import DestructiveSQLError, check_sql, maintenance_session


class _Cursor:
    def __init__(self, typmod: int) -> None:
        self.typmod = typmod

    def fetchone(self):
        return (self.typmod,)


class _Connection:
    def __init__(self, typmod: int, ran: list[str]) -> None:
        self.typmod, self.ran = typmod, ran

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False

    def execute(self, sql, params=None):
        self.ran.append(" ".join(sql.split()))
        return _Cursor(self.typmod)

    def commit(self) -> None:
        pass


@pytest.mark.parametrize(
    "typmod", [-1, 2052], ids=["current-column", "old-fixed-size-column"]
)
def test_initialize_database_passes_the_guard(
    monkeypatch: pytest.MonkeyPatch, typmod: int
) -> None:
    ran: list[str] = []
    monkeypatch.setattr(
        database,
        "psycopg",
        types.SimpleNamespace(connect=lambda url: _Connection(typmod, ran)),
    )
    monkeypatch.setattr(database, "register_vector", lambda connection: None)
    with maintenance_session():
        database.initialize_database(
            "postgresql://unused", 2048
        )  # raises if any statement is refused
    assert any("FROM pg_attribute" in sql for sql in ran)
    assert any(sql.startswith("CREATE INDEX") for sql in ran)
    if typmod != -1:
        assert "DROP INDEX IF EXISTS resume_chunks_embedding_hnsw" in ran
        assert any(sql.startswith("ALTER TABLE semantic_cache") for sql in ran)


def test_schema_setup_is_refused_outside_maintenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        database,
        "psycopg",
        types.SimpleNamespace(connect=lambda url: _Connection(-1, [])),
    )
    monkeypatch.setattr(database, "register_vector", lambda connection: None)
    with pytest.raises(DestructiveSQLError):
        database.initialize_database("postgresql://unused", 2048)


def test_app_index_drops_only_in_maintenance() -> None:
    assert (
        check_sql(
            "DROP INDEX IF EXISTS resume_chunks_embedding_hnsw", "maintenance"
        )
        == "drop_index"
    )
    assert (
        check_sql(
            "DROP INDEX IF EXISTS semantic_cache_embedding_halfvec_hnsw",
            "maintenance",
        )
        == "drop_index"
    )
    with pytest.raises(DestructiveSQLError):
        check_sql(
            "DROP INDEX IF EXISTS resume_chunks_embedding_hnsw", "request"
        )


@pytest.mark.parametrize(
    "sql",
    [
        "DROP INDEX pg_class_oid_index",  # a system index
        "DROP INDEX IF EXISTS users_pkey",  # not an app table's index
        # One foreign name is enough.
        "DROP INDEX resume_chunks_x, pg_class_oid_index",
        "DROP TABLE resume_chunks",
    ],
)
def test_other_drops_stay_blocked_in_maintenance(sql: str) -> None:
    with pytest.raises(DestructiveSQLError):
        check_sql(sql, "maintenance")


def test_operator_class_is_not_a_table() -> None:
    sql = (
        "CREATE INDEX IF NOT EXISTS "
        "resume_chunks_embedding_halfvec_2048_hnsw ON resume_chunks "
        "USING hnsw ((embedding::halfvec(2048)) halfvec_cosine_ops)"
    )
    assert check_sql(sql, "maintenance") == "create"
    with pytest.raises(DestructiveSQLError):  # the real table is still checked
        check_sql(
            sql.replace("ON resume_chunks", "ON pg_authid"), "maintenance"
        )
    with pytest.raises(DestructiveSQLError):
        check_sql(sql, "request")


def test_only_the_exact_catalog_lookups_are_allowed() -> None:
    lookup = (
        "SELECT atttypmod FROM pg_attribute WHERE attrelid = "
        "'{table}'::regclass AND attname = 'embedding' AND NOT attisdropped"
    )
    for table in ("resume_chunks", "semantic_cache"):
        assert check_sql(lookup.format(table=table), "maintenance") == "select"
        with pytest.raises(DestructiveSQLError):
            check_sql(lookup.format(table=table), "request")
    for sql in (
        lookup.format(table="pg_authid"),
        "SELECT * FROM pg_attribute",
        "SELECT rolpassword FROM pg_authid",
        lookup.format(table="resume_chunks")
        + " UNION SELECT usename FROM pg_user",
    ):
        with pytest.raises(DestructiveSQLError):
            check_sql(sql, "maintenance")


def test_a_full_upload_rebuild_passes_the_guard_including_the_inserts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ingest_resume end to end, as the admin upload runs it: in a background
    thread, with no maintenance context set by the caller. The real
    initialize_database and replace_resume_chunks (TRUNCATE + INSERT) go
    through the real guard; only the network and the database are faked."""
    import threading

    import app.ingest as ingest_module
    from app.settings import Settings

    ran: list[str] = []
    inserted: list[tuple] = []

    class Connection(_Connection):
        def cursor(self):
            return self

        def executemany(self, sql, rows):
            self.ran.append(" ".join(sql.split()))
            inserted.extend(rows)

    class FakeEmbeddings:
        def __init__(self, **_kwargs) -> None:
            pass

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[0.1] * 2048 for _ in texts]

    monkeypatch.setattr(
        database,
        "psycopg",
        types.SimpleNamespace(connect=lambda url: Connection(-1, ran)),
    )
    monkeypatch.setattr(database, "register_vector", lambda connection: None)
    monkeypatch.setattr(
        ingest_module,
        "read_resume_chunks",
        lambda _path: [("Python, RAG", {"page": 1})] * 3,
    )
    monkeypatch.setattr(ingest_module, "OpenRouterEmbeddings", FakeEmbeddings)

    outcome: dict[str, object] = {}

    def upload_rebuild() -> None:
        try:
            outcome["count"] = ingest_module.ingest_resume(
                Settings(), upload=False
            )
        except (
            DestructiveSQLError,
            ValueError,
            TypeError,
            AttributeError,
        ) as error:  # surfaced below
            outcome["error"] = error

    worker = threading.Thread(target=upload_rebuild)
    worker.start()
    worker.join()

    assert "error" not in outcome, outcome.get("error")
    assert outcome["count"] == 3 and len(inserted) == 3
    assert "TRUNCATE TABLE resume_chunks RESTART IDENTITY" in ran
    assert any(sql.startswith("INSERT INTO resume_chunks") for sql in ran)


def test_the_insert_is_refused_outside_maintenance() -> None:
    sql = (
        "INSERT INTO resume_chunks (content, metadata, embedding) VALUES "
        "(%s, %s, %s)"
    )
    assert check_sql(sql, "maintenance") == "insert"
    with pytest.raises(DestructiveSQLError):
        check_sql(sql, "request")
