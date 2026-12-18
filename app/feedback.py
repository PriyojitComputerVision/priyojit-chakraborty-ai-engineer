"""Thumbs up / thumbs down on the assistant's answers, stored in PostgreSQL.

Every completed answer gets a random ``answer_id`` that the page sends back
with the vote (POST /api/feedback). The server keeps what it needs for the
vote in memory for a few hours (:class:`AnswerRegistry`), so the page never
gets to say what the question or the answer was: a vote can only be given on
an answer this server really gave, in the same browser session.

A thumbs down needs a reason (the Feedback agent asks "what went wrong?").

Each vote is stored in ``answer_feedback`` with:

* the rating, and the visitor's comment exactly as written (a thumbs down
  always has one);
* the question **exactly as typed**, before the redaction step and before any
  block, and also the question after redaction (what the agent saw). For a
  question the input guardrails blocked, the reasons it was blocked are kept
  too, so the admin can see whether the block was right. The chat history
  (``chat_transcripts``) stores only a placeholder for those;
* the answer the agent gave, its outcome (agent, cache, refusal...) and a
  SHA-256 digest of the session id (never the id itself).

Because the question and comment are kept unredacted, anything personal a
visitor typed (an email, a phone or card number) is in this table: it is read
only on the admin panel, and only the newest ``max_rows`` votes are kept.

Feedback rows are not pruned with the chat history: only the newest
``max_rows`` votes are kept. Recording is best effort: a database problem never
breaks the visitor's chat.
"""

import logging
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import psycopg

from app.sql_guard import guarded_execute, maintenance_session

logger = logging.getLogger(__name__)

MAX_TEXT = 4000
MAX_COMMENT = 500
MIN_DOWN_COMMENT = 3
RATINGS = ("up", "down")
# How long after an answer the visitor can still vote on it.
PENDING_TTL_SECONDS = 6 * 60 * 60
MAX_PENDING = 5000


@dataclass(frozen=True)
class AnsweredTurn:
    session_digest: str
    raw_question: str
    question: str
    answer: str
    outcome: str
    blocked: bool
    block_reasons: tuple[str, ...]
    created: float


class AnswerRegistry:
    """Answers that can still be voted on, by answer_id (in memory, bounded,
    expiring).
    """

    def __init__(
        self, ttl: float = PENDING_TTL_SECONDS, max_items: int = MAX_PENDING
    ) -> None:
        self._ttl = ttl
        self._max_items = max_items
        self._items: OrderedDict[str, AnsweredTurn] = OrderedDict()
        self._lock = threading.Lock()

    def _expire(self, now: float) -> None:
        while self._items:
            answer_id, turn = next(iter(self._items.items()))
            if (
                now - turn.created <= self._ttl
                and len(self._items) <= self._max_items
            ):
                break
            del self._items[answer_id]

    def remember(
        self,
        session_digest: str,
        raw_question: str,
        question: str,
        answer: str,
        outcome: str,
        blocked: bool = False,
        block_reasons: tuple[str, ...] = (),
    ) -> str:
        answer_id = secrets.token_urlsafe(18)
        now = time.monotonic()
        with self._lock:
            self._items[answer_id] = AnsweredTurn(
                session_digest=session_digest,
                raw_question=_storable(raw_question),
                question=_storable(question),
                answer=_storable(answer),
                outcome=outcome[:40],
                blocked=blocked,
                block_reasons=tuple(block_reasons),
                created=now,
            )
            self._expire(now)
        return answer_id

    def get(self, answer_id: str, session_digest: str) -> AnsweredTurn | None:
        """The answer, only for the session it was given in and while it can be
        voted on.
        """
        with self._lock:
            self._expire(time.monotonic())
            turn = self._items.get(answer_id)
        if turn is None or not secrets.compare_digest(
            turn.session_digest, session_digest
        ):
            return None
        return turn

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


def _storable(text: str, limit: int = MAX_TEXT) -> str:
    """Kept as written, trimmed to size (PostgreSQL text cannot hold NUL)."""
    return text.replace("\x00", "")[:limit]


ANSWERS = AnswerRegistry()


class FeedbackError(ValueError):
    """A vote the server won't store; the message is shown to the visitor."""


def clean_vote(rating: str, comment: str) -> tuple[str, str]:
    """Validate a vote: thumbs down needs a reason. Returns (rating, trimmed
    comment).
    """
    if rating not in RATINGS:
        raise FeedbackError("Unknown rating.")
    comment = _storable(comment.strip(), MAX_COMMENT)
    if rating == "down" and len(" ".join(comment.split())) < MIN_DOWN_COMMENT:
        raise FeedbackError(
            "Please tell us what went wrong, so the answers can get better."
        )
    return rating, comment


def ensure_feedback_table(database_url: str) -> None:
    with maintenance_session(), psycopg.connect(database_url) as connection:
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS answer_feedback (
                id BIGSERIAL PRIMARY KEY,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                answer_id TEXT NOT NULL UNIQUE,
                session_digest TEXT NOT NULL,
                rating TEXT NOT NULL,
                comment TEXT NOT NULL DEFAULT '',
                question_raw TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                outcome TEXT NOT NULL,
                blocked BOOLEAN NOT NULL DEFAULT false,
                block_reasons TEXT NOT NULL DEFAULT ''
            )
            """,
        )
        guarded_execute(
            connection,
            "CREATE INDEX IF NOT EXISTS answer_feedback_created_idx ON "
            "answer_feedback (created_at)",
        )


def record_feedback(
    database_url: str,
    answer_id: str,
    turn: AnsweredTurn,
    rating: str,
    comment: str,
    max_rows: int,
) -> None:
    """Store a vote (a second vote on the same answer replaces the first) and
    keep only the newest ``max_rows`` votes."""
    if not database_url or max_rows <= 0:
        return
    try:
        with psycopg.connect(database_url) as connection:
            guarded_execute(
                connection,
                """
                INSERT INTO answer_feedback
                    (answer_id, session_digest, rating, comment,
                    question_raw, question,
                     answer, outcome, blocked, block_reasons)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (answer_id) DO UPDATE SET
                    rating = EXCLUDED.rating,
                    comment = EXCLUDED.comment,
                    created_at = now()
                """,
                (
                    answer_id,
                    turn.session_digest,
                    rating,
                    comment,
                    turn.raw_question,
                    turn.question,
                    turn.answer,
                    turn.outcome,
                    turn.blocked,
                    ",".join(turn.block_reasons),
                ),
            )
            guarded_execute(
                connection,
                """
                DELETE FROM answer_feedback
                WHERE id NOT IN (
                    SELECT id FROM answer_feedback ORDER BY created_at DESC,
                    id DESC LIMIT %s
                )
                """,
                (max_rows,),
            )
    except psycopg.Error:
        logger.exception(
            "Could not store answer feedback; the chat was not affected."
        )


def list_feedback(database_url: str, limit: int) -> dict[str, Any]:
    """Vote totals and the newest votes, newest first."""
    with psycopg.connect(database_url) as connection:
        totals = guarded_execute(
            connection,
            """
            SELECT count(*) FILTER (WHERE rating = 'up'),
                   count(*) FILTER (WHERE rating = 'down')
            FROM answer_feedback
            """,
        ).fetchone()
        rows = guarded_execute(
            connection,
            """
            SELECT created_at, session_digest, rating, comment, question_raw,
            question,
                   answer, outcome, blocked, block_reasons
            FROM answer_feedback ORDER BY created_at DESC, id DESC LIMIT %s
            """,
            (limit,),
        ).fetchall()
    up, down = totals or (0, 0)
    return {
        "up": int(up or 0),
        "down": int(down or 0),
        "items": [
            {
                "created_at": created_at,
                "session": str(digest)[:10],
                "rating": rating,
                "comment": comment,
                "question_raw": question_raw,
                "question": question,
                "answer": answer,
                "outcome": outcome,
                "blocked": bool(blocked),
                "block_reasons": [
                    reason
                    for reason in str(reasons or "").split(",")
                    if reason
                ],
            }
            for (
                created_at,
                digest,
                rating,
                comment,
                question_raw,
                question,
                answer,
                outcome,
                blocked,
                reasons,
            ) in rows
        ],
    }
