"""Visitor chat history for the admin panel (latest N conversations only).

Each answered turn is stored with:

* the question **after** the input guardrails, so emails, phone numbers and
  other PII the guardrails redact are never stored, and blocked
  prompt-injection text is replaced by a placeholder;
* the answer, its outcome (agent, cache, refusal...) and cited pages;
* a SHA-256 digest of the session id (never the id itself), used only to
  group turns into conversations.

Only the ``max_conversations`` most recent conversations are kept; older ones
are deleted on every write. Recording is best effort: a database problem never
breaks the visitor's chat.
"""

import logging
from collections import OrderedDict
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.sql_guard import guarded_execute, maintenance_session

logger = logging.getLogger(__name__)

BLOCKED_QUESTION_PLACEHOLDER = "[blocked by input guardrails]"
MAX_TEXT = 4000


def ensure_chat_log_table(database_url: str) -> None:
    with maintenance_session(), psycopg.connect(database_url) as connection:
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS chat_transcripts (
                id BIGSERIAL PRIMARY KEY,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                session_digest TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                outcome TEXT NOT NULL,
                source_pages JSONB NOT NULL DEFAULT '[]'::jsonb
            )
            """,
        )
        guarded_execute(
            connection,
            """
            CREATE INDEX IF NOT EXISTS chat_transcripts_session_idx
            ON chat_transcripts (session_digest, created_at)
            """,
        )


def _source_pages(sources: list[dict[str, Any]] | None) -> list[int]:
    pages: set[int] = set()
    for source in sources or []:
        page = source.get("page") if isinstance(source, dict) else None
        if isinstance(page, int):
            pages.add(page)
    return sorted(pages)


def record_chat_turn(
    database_url: str,
    session_digest: str,
    question: str,
    answer: str,
    outcome: str,
    sources: list[dict[str, Any]] | None,
    max_conversations: int,
) -> None:
    """Store one turn and prune to the newest ``max_conversations``
    conversations.
    """
    if not database_url or max_conversations <= 0:
        return
    try:
        with psycopg.connect(database_url) as connection:
            guarded_execute(
                connection,
                """
                INSERT INTO chat_transcripts
                    (session_digest, question, answer, outcome, source_pages)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    session_digest,
                    question[:MAX_TEXT],
                    answer[:MAX_TEXT],
                    outcome[:40],
                    Jsonb(_source_pages(sources)),
                ),
            )
            guarded_execute(
                connection,
                """
                DELETE FROM chat_transcripts
                WHERE session_digest NOT IN (
                    SELECT session_digest FROM chat_transcripts
                    GROUP BY session_digest
                    ORDER BY max(created_at) DESC
                    LIMIT %s
                )
                """,
                (max_conversations,),
            )
    except psycopg.Error:
        logger.exception(
            "Could not store the chat transcript; the chat was not affected."
        )


def list_chat_conversations(
    database_url: str, max_conversations: int
) -> list[dict[str, Any]]:
    """Newest conversations first; each one's turns oldest first."""
    with psycopg.connect(database_url) as connection:
        rows = guarded_execute(
            connection,
            """
            SELECT t.session_digest, t.created_at, t.question, t.answer,
            t.outcome,
                   t.source_pages
            FROM chat_transcripts AS t
            JOIN (
                SELECT session_digest, max(created_at) AS last_at
                FROM chat_transcripts
                GROUP BY session_digest
                ORDER BY last_at DESC
                LIMIT %s
            ) AS recent USING (session_digest)
            ORDER BY recent.last_at DESC, t.created_at ASC
            """,
            (max_conversations,),
        ).fetchall()
    conversations: OrderedDict[str, dict[str, Any]] = OrderedDict()
    for digest, created_at, question, answer, outcome, pages in rows:
        conversation = conversations.setdefault(
            digest,
            {"session": digest[:10], "started_at": created_at, "turns": []},
        )
        conversation["turns"].append(
            {
                "created_at": created_at,
                "question": question,
                "answer": answer,
                "outcome": outcome,
                "pages": list(pages or []),
            }
        )
        conversation["last_at"] = created_at
    return list(conversations.values())
