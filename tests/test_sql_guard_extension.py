"""Re-indexing needs pgvector: `CREATE EXTENSION IF NOT EXISTS vector`.

sqlglot parses it as a generic Command, which the guard refuses, so every
re-index failed at its first statement ("Command statements are not allowed")
and the live index stayed at a few chunks. Only that exact statement is
allowed, and only during maintenance.
"""

import pytest

from app.sql_guard import (
    DestructiveSQLError,
    check_sql,
    guarded_execute,
    maintenance_session,
)


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE EXTENSION IF NOT EXISTS vector",
        "create extension if not exists vector;",
        "  CREATE   EXTENSION IF NOT EXISTS   VECTOR  ",
    ],
)
def test_pgvector_extension_is_allowed_during_maintenance(sql: str) -> None:
    assert check_sql(sql, "maintenance") == "create_extension"


def test_never_during_requests() -> None:
    with pytest.raises(DestructiveSQLError):
        check_sql("CREATE EXTENSION IF NOT EXISTS vector", "request")


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE EXTENSION IF NOT EXISTS plpython3u",
        "CREATE EXTENSION IF NOT EXISTS vector; DROP TABLE resume_chunks",
        "CREATE EXTENSION dblink",
        "ALTER SYSTEM SET log_statement = 'none'",
        "VACUUM FULL",
    ],
)
def test_other_commands_stay_blocked_even_in_maintenance(sql: str) -> None:
    with pytest.raises(DestructiveSQLError):
        check_sql(sql, "maintenance")


def test_ingestion_path_runs_the_statement() -> None:
    ran: list[str] = []

    class Connection:
        def execute(self, sql, params=None):
            ran.append(sql)

    with maintenance_session():
        guarded_execute(Connection(), "CREATE EXTENSION IF NOT EXISTS vector")
    assert ran == ["CREATE EXTENSION IF NOT EXISTS vector"]
