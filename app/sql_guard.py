"""AST-based SQL guard: block destructive statements before they reach PostgreSQL.

Every statement the app executes is parsed with sqlglot (PostgreSQL dialect) and
checked against a per-context policy *on the syntax tree*, not with regexes:

``request`` (chat, download, citation, drift checks)
    * exactly one statement; SELECT, plus INSERT/UPDATE (upserts) and DELETE on
      the app's cache/quota/audit tables only;
    * DELETE and UPDATE must have a WHERE clause (no table wipes);
    * no DDL (CREATE/ALTER/DROP/TRUNCATE), GRANT/REVOKE, COPY, or SET;
    * no dangerous functions (pg_sleep, pg_read_file, dblink, lo_import, ...).

``maintenance`` (ingestion; requires the RBAC/ABAC ``db:maintain`` grant)
    * additionally CREATE TABLE/INDEX/EXTENSION, ALTER TABLE, DROP INDEX, and
      TRUNCATE on the app's own tables. DROP TABLE/SCHEMA/DATABASE is never allowed.

Combined with parameterised queries this stops both SQL injection and
accidental or model-induced destructive actions.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Any, Literal

import sqlglot
from sqlglot import exp

Context = Literal["request", "maintenance"]

APP_TABLES = frozenset(
    {
        "resume_chunks",
        "semantic_cache",
        "daily_call_usage",
        "audit_events",
        "contact_messages",
        "certificates",
        "chat_transcripts",
        "openrouter_key_usage",
        "site_visitors",
        "link_clicks",
        "answer_feedback",
    }
)
REQUEST_WRITABLE = frozenset(
    {
        "semantic_cache",
        "daily_call_usage",
        "audit_events",
        "contact_messages",
        "certificates",
        "chat_transcripts",
        "openrouter_key_usage",
        "site_visitors",
        "link_clicks",
        "answer_feedback",
    }
)
DANGEROUS_FUNCTIONS = frozenset(
    {
        "pg_sleep",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "lo_import",
        "lo_export",
        "dblink",
        "dblink_exec",
        "set_config",
        "query_to_xml",
    }
)


class DestructiveSQLError(PermissionError):
    pass


# Maintenance statements sqlglot cannot model (it parses them as a generic
# Command, which is refused everywhere else). Only these exact statements, and
# only in the maintenance context: ingestion needs pgvector before it can
# create resume_chunks, and without this every re-index failed at its first line.
MAINTENANCE_COMMANDS = frozenset({"create extension if not exists vector"})


def _normalized(sql: str) -> str:
    return " ".join(sql.split()).rstrip(";").strip().casefold()


def _tables(node: exp.Expression) -> set[str]:
    return {table.name.casefold() for table in node.find_all(exp.Table) if table.name}


def _target_table(statement: exp.Expression) -> str:
    target = statement.this
    if isinstance(target, exp.Schema):
        target = target.this
    if isinstance(target, exp.Table):
        return target.name.casefold()
    table = statement.find(exp.Table)
    return table.name.casefold() if table else ""


def _function_names(statement: exp.Expression) -> set[str]:
    names = set()
    for function in statement.find_all(exp.Func):
        if isinstance(function, exp.Anonymous):
            names.add(str(function.this).casefold())
        else:
            names.add(function.sql_name().casefold())
    return names


@lru_cache(maxsize=256)
def check_sql(sql: str, context: Context = "request") -> str:
    """Validate ``sql`` for ``context``; return the statement kind or raise."""
    if context == "maintenance" and _normalized(sql) in MAINTENANCE_COMMANDS:
        return "create_extension"
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.ParseError as error:
        raise DestructiveSQLError("SQL could not be parsed; refusing to run it.") from error
    if len(statements) != 1:
        raise DestructiveSQLError("Exactly one SQL statement is allowed per call.")
    statement = statements[0]

    dangerous = _function_names(statement) & DANGEROUS_FUNCTIONS
    if dangerous:
        raise DestructiveSQLError(f"Blocked dangerous SQL function(s): {sorted(dangerous)}.")
    if isinstance(statement, (exp.Grant, exp.Copy, exp.Set, exp.Command)):
        raise DestructiveSQLError(f"{type(statement).__name__} statements are not allowed.")

    unknown = _tables(statement) - APP_TABLES
    # Pseudo-tables such as CURRENT_DATE never appear as exp.Table, so any other
    # table name is outside the app's schema (e.g. pg_shadow, information_schema).
    if unknown:
        raise DestructiveSQLError(f"Access to non-application tables: {sorted(unknown)}.")

    if isinstance(statement, exp.Drop):
        kind = str(statement.args.get("kind") or "").upper()
        if context == "maintenance" and kind == "INDEX":
            return "drop_index"
        raise DestructiveSQLError(f"DROP {kind or 'statement'} is never allowed.")

    if isinstance(statement, exp.TruncateTable):
        if context == "maintenance":
            return "truncate"
        raise DestructiveSQLError("TRUNCATE is only allowed during maintenance.")

    if isinstance(statement, (exp.Create, exp.Alter)):
        if context == "maintenance":
            return type(statement).__name__.casefold()
        raise DestructiveSQLError("Schema changes are only allowed during maintenance.")

    if isinstance(statement, (exp.Delete, exp.Update)):
        verb = type(statement).__name__.upper()
        if statement.args.get("where") is None:
            raise DestructiveSQLError(f"{verb} without WHERE would affect every row.")
        if context == "request" and _target_table(statement) not in REQUEST_WRITABLE:
            raise DestructiveSQLError(f"{verb} on {_target_table(statement)} is not allowed.")
        return verb.casefold()

    if isinstance(statement, exp.Insert):
        table = _target_table(statement)
        if context == "request" and table not in REQUEST_WRITABLE:
            raise DestructiveSQLError(f"INSERT into {table} is not allowed during requests.")
        return "insert"

    if isinstance(statement, exp.Select | exp.Union):
        return "select"

    raise DestructiveSQLError(f"{type(statement).__name__} statements are not allowed.")


_context: ContextVar[Context] = ContextVar("sql_guard_context", default="request")


@contextmanager
def maintenance_session() -> Iterator[None]:
    """Allow schema/maintenance SQL (ingestion only) for the enclosed block."""
    token = _context.set("maintenance")
    try:
        yield
    finally:
        _context.reset(token)


def current_context() -> Context:
    return _context.get()


def guarded_execute(connection: Any, sql: str, params: Any = None) -> Any:
    """``connection.execute`` with the AST policy for the current context applied first."""
    check_sql(" ".join(sql.split()), _context.get())
    return connection.execute(sql, params) if params is not None else connection.execute(sql)
