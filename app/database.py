from collections.abc import Sequence
from typing import Any

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb

from app.settings import Settings
from app.sql_guard import check_sql, current_context, guarded_execute


def initialize_database(database_url: str, embedding_dimension: int = 2048) -> None:
    if embedding_dimension != 2048:
        raise ValueError("The configured embedding dimension must be 2048.")
    with psycopg.connect(database_url) as connection:
        guarded_execute(connection, "CREATE EXTENSION IF NOT EXISTS vector")
        connection.commit()
        register_vector(connection)
        guarded_execute(connection, 
            """
            CREATE TABLE IF NOT EXISTS resume_chunks (
                id BIGSERIAL PRIMARY KEY,
                content TEXT NOT NULL,
                metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                embedding vector NOT NULL,
                search_vector tsvector GENERATED ALWAYS AS
                    (to_tsvector('english', content)) STORED
            )
            """
        )
        resume_dimension = guarded_execute(connection, 
            """
            SELECT atttypmod
            FROM pg_attribute
            WHERE attrelid = 'resume_chunks'::regclass
              AND attname = 'embedding'
              AND NOT attisdropped
            """
        ).fetchone()
        if resume_dimension and resume_dimension[0] != -1:
            guarded_execute(connection, "DROP INDEX IF EXISTS resume_chunks_embedding_hnsw")
            guarded_execute(connection, 
                """
                ALTER TABLE resume_chunks
                ALTER COLUMN embedding TYPE vector USING embedding::vector
                """
            )
        guarded_execute(connection, 
            "DROP INDEX IF EXISTS resume_chunks_embedding_halfvec_hnsw"
        )
        guarded_execute(connection, 
            """
            CREATE INDEX IF NOT EXISTS
                resume_chunks_embedding_halfvec_2048_hnsw
            ON resume_chunks USING hnsw
                ((embedding::halfvec(2048)) halfvec_cosine_ops)
            """
        )
        guarded_execute(connection, 
            """
            CREATE INDEX IF NOT EXISTS resume_chunks_search_gin
            ON resume_chunks USING gin (search_vector)
            """
        )
        guarded_execute(connection, 
            """
            CREATE TABLE IF NOT EXISTS semantic_cache (
                id BIGSERIAL PRIMARY KEY,
                scope TEXT NOT NULL,
                question_key TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                embedding vector NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                expires_at TIMESTAMPTZ NOT NULL,
                UNIQUE (scope, question_key)
            )
            """
        )
        guarded_execute(connection, 
            """
            ALTER TABLE semantic_cache
            ADD COLUMN IF NOT EXISTS sources JSONB NOT NULL DEFAULT '[]'::jsonb
            """
        )
        guarded_execute(connection, 
            """
            CREATE INDEX IF NOT EXISTS semantic_cache_expires_at_idx
            ON semantic_cache (expires_at)
            """
        )
        cache_dimension = guarded_execute(connection, 
            """
            SELECT atttypmod
            FROM pg_attribute
            WHERE attrelid = 'semantic_cache'::regclass
              AND attname = 'embedding'
              AND NOT attisdropped
            """
        ).fetchone()
        if cache_dimension and cache_dimension[0] != -1:
            guarded_execute(connection, "DROP INDEX IF EXISTS semantic_cache_embedding_hnsw")
            guarded_execute(connection, 
                """
                ALTER TABLE semantic_cache
                ALTER COLUMN embedding TYPE vector USING embedding::vector
                """
            )
        guarded_execute(connection, 
            "DROP INDEX IF EXISTS semantic_cache_embedding_halfvec_hnsw"
        )
        guarded_execute(connection, 
            """
            CREATE INDEX IF NOT EXISTS
                semantic_cache_embedding_halfvec_2048_hnsw
            ON semantic_cache USING hnsw
                ((embedding::halfvec(2048)) halfvec_cosine_ops)
            """
        )
        guarded_execute(connection, 
            """
            CREATE TABLE IF NOT EXISTS daily_call_usage (
                usage_date DATE PRIMARY KEY DEFAULT CURRENT_DATE,
                calls INTEGER NOT NULL CHECK (calls >= 0)
            )
            """
        )
        guarded_execute(connection, 
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id BIGSERIAL PRIMARY KEY,
                occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                actor TEXT NOT NULL,
                session_digest TEXT,
                action TEXT NOT NULL,
                outcome TEXT NOT NULL,
                details JSONB NOT NULL DEFAULT '{}'::jsonb
            )
            """
        )
        guarded_execute(connection, 
            """
            CREATE INDEX IF NOT EXISTS audit_events_occurred_at_idx
            ON audit_events (occurred_at DESC)
            """
        )
        connection.commit()


def replace_resume_chunks(
    settings: Settings,
    chunks: Sequence[tuple[str, dict[str, Any], list[float]]],
) -> int:
    dimensions = {len(embedding) for _, _, embedding in chunks}
    if dimensions and dimensions != {settings.embedding_dimension}:
        raise ValueError(
            f"Resume chunks must use {settings.embedding_dimension}-dimensional embeddings."
        )
    with psycopg.connect(settings.database_url) as connection:
        register_vector(connection)
        guarded_execute(connection, "TRUNCATE TABLE resume_chunks RESTART IDENTITY")
        guarded_execute(connection, "TRUNCATE TABLE semantic_cache RESTART IDENTITY")
        insert_sql = """
                INSERT INTO resume_chunks (content, metadata, embedding)
                VALUES (%s, %s, %s)
                """
        check_sql(" ".join(insert_sql.split()), current_context())
        with connection.cursor() as cursor:
            cursor.executemany(
                insert_sql,
                [
                    (content, Jsonb(metadata), Vector(embedding))
                    for content, metadata, embedding in chunks
                ],
            )
        return len(chunks)


def reserve_daily_call(database_url: str, daily_limit: int) -> bool:
    """Count one model-backed turn against today's budget (day = IST date)."""
    from app.usage import ist_today

    with psycopg.connect(database_url) as connection:
        result = guarded_execute(connection, 
            """
            INSERT INTO daily_call_usage (usage_date, calls)
            VALUES (%s, 1)
            ON CONFLICT (usage_date) DO UPDATE
            SET calls = daily_call_usage.calls + 1
            WHERE daily_call_usage.calls < %s
            RETURNING calls
            """,
            (ist_today(), daily_limit),
        ).fetchone()
        return result is not None


def write_audit_event(
    database_url: str,
    actor: str,
    session_digest: str | None,
    action: str,
    outcome: str,
    details: dict[str, Any],
    retention_days: int,
) -> None:
    with psycopg.connect(database_url) as connection:
        guarded_execute(connection, 
            """
            INSERT INTO audit_events (actor, session_digest, action, outcome, details)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (actor, session_digest, action, outcome, Jsonb(details)),
        )
        guarded_execute(connection, 
            """
            DELETE FROM audit_events
            WHERE occurred_at < now() - (%s * interval '1 day')
            """,
            (retention_days,),
        )
