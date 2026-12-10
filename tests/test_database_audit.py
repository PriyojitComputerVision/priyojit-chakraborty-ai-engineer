from typing import Any, Self

import pytest

from app import database


class FakeConnection:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...] | None]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(
        self,
        statement: str,
        params: tuple[Any, ...] | None = None,
    ) -> None:
        self.calls.append((statement, params))


def test_audit_values_are_bound_not_interpolated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    monkeypatch.setattr(database.psycopg, "connect", lambda _url: connection)

    database.write_audit_event(
        "postgresql://test",
        actor="visitor'; DROP TABLE audit_events; --",
        session_digest="session-digest",
        action="resume_chat",
        outcome="answered",
        details={"calls_remaining": 4},
        retention_days=180,
    )

    insert, cleanup = connection.calls
    assert "DROP TABLE" not in insert[0]
    assert insert[1] is not None
    assert insert[1][0].startswith("visitor'; DROP TABLE")
    assert "%s" in insert[0]
    assert cleanup[1] == (180,)
