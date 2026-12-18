from collections.abc import Sequence
from typing import Any

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb

from app.settings import Settings
from app.sql_guard import guarded_execute
from app.ttl_cache import TTLCache

RRF_K = 60
# Passages per search (top-k). With 1200-character chunks (app.index_sync),
# 8 passages give the model about as much resume text as 5 of the old
# 2000-character chunks did, while each citation points at a smaller passage.
TOP_K = 8

# Exact-repeat answers (normalised question -> (answer, sources)) served
# without an embedding, database, or model call. Cleared whenever the index is
# rebuilt.
ANSWER_CACHE: TTLCache[tuple[str, list[dict[str, Any]]]] = TTLCache(
    ttl_seconds=3_600, max_entries=512
)


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[dict[str, Any]]],
    rank_constant: int = RRF_K,
) -> list[dict[str, Any]]:
    scores: dict[int, float] = {}
    documents: dict[int, dict[str, Any]] = {}
    for ranked_list in ranked_lists:
        for rank, document in enumerate(ranked_list, start=1):
            identifier = int(document["id"])
            scores[identifier] = scores.get(identifier, 0.0) + 1.0 / (
                rank_constant + rank
            )
            documents[identifier] = {
                **documents.get(identifier, {}),
                **document,
            }
    return [
        {**documents[identifier], "score": score}
        for identifier, score in sorted(
            scores.items(), key=lambda item: item[1], reverse=True
        )
    ]


def semantic_cache_hit(similarity: float, threshold: float) -> bool:
    return similarity >= threshold


def connect(database_url: str) -> psycopg.Connection[Any]:
    connection = psycopg.connect(database_url)
    register_vector(connection)
    return connection


class HybridRetriever:
    def __init__(self, settings: Settings, embeddings: Any) -> None:
        self.settings = settings
        self.embeddings = embeddings

    def search(
        self,
        query: str,
        limit: int = TOP_K,
        query_vector: list[float] | None = None,
    ) -> list[dict[str, Any]]:
        vector_results, keyword_results = self._ranked_lists(
            query, limit, query_vector
        )
        return reciprocal_rank_fusion([vector_results, keyword_results])[
            :limit
        ]

    def search_many(
        self, queries: Sequence[str], limit: int = TOP_K
    ) -> list[dict[str, Any]]:
        """Search several sub-questions and fuse the rankings, so passages for
        every part of a multi-part question come back in one result list."""
        unique = list(
            dict.fromkeys(
                " ".join(query.split()) for query in queries if query.strip()
            )
        )
        if len(unique) <= 1:
            return self.search(unique[0] if unique else "", limit)
        embed_many = getattr(self.embeddings, "embed_queries", None)
        vectors = (
            embed_many(unique)
            if callable(embed_many)
            else [self.embeddings.embed_query(query) for query in unique]
        )
        ranked: list[list[dict[str, Any]]] = []
        for query, vector in zip(unique, vectors, strict=True):
            ranked.extend(self._ranked_lists(query, limit, vector))
        # A little more room than one question gets, so each part keeps its
        # evidence.
        return reciprocal_rank_fusion(ranked)[: limit + len(unique) - 1]

    def vector_search(
        self,
        query: str,
        limit: int = 5,
        query_vector: list[float] | None = None,
    ) -> list[dict[str, Any]]:
        """Raw pgvector (cosine) ranking, before keyword fusion - for
        evaluation.
        """
        return self._ranked_lists(query, limit, query_vector)[0]

    def _ranked_lists(
        self,
        query: str,
        limit: int,
        query_vector: list[float] | None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        vector = Vector(query_vector or self.embeddings.embed_query(query))
        with connect(self.settings.database_url) as connection:
            vector_rows = guarded_execute(
                connection,
                """
                SELECT id, content, metadata,
                    1 - (embedding::halfvec(2048) <=> %s::halfvec(2048))
                        AS similarity
                FROM resume_chunks
                ORDER BY embedding::halfvec(2048) <=> %s::halfvec(2048)
                LIMIT %s
                """,
                (vector, vector, limit),
            ).fetchall()
            keyword_rows = guarded_execute(
                connection,
                """
                SELECT id, content, metadata,
                    ts_rank_cd(search_vector, websearch_to_tsquery('english',
                    %s)) AS keyword_score
                FROM resume_chunks
                WHERE search_vector @@ websearch_to_tsquery('english', %s)
                ORDER BY ts_rank_cd(search_vector,
                websearch_to_tsquery('english', %s)) DESC
                LIMIT %s
                """,
                (query, query, query, limit),
            ).fetchall()

        vector_results = [
            _row_to_document(row, "similarity") for row in vector_rows
        ]
        keyword_results = [
            _row_to_document(row, "keyword_score") for row in keyword_rows
        ]
        return vector_results, keyword_results

    def is_resume_related(self, results: Sequence[dict[str, Any]]) -> bool:
        return bool(results) and (
            max(float(result.get("similarity", 0.0)) for result in results)
            >= self.settings.resume_relevance_threshold
            or any(
                float(result.get("keyword_score", 0.0)) > 0
                for result in results
            )
        )


# Answers are cached under a versioned scope. Bump the version whenever the
# rules that shape answers change (redaction, prompt, citations): answers
# cached under the old rules are then never served, and expire on their own (72
# h). v2: contact details are no longer redacted; v1 answers said
# [REDACTED_EMAIL].
ANSWER_CACHE_SCOPE = "resume_public:v2"


class SemanticAnswerCache:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def lookup(
        self, query_vector: list[float], scope: str = ANSWER_CACHE_SCOPE
    ) -> tuple[str, list[dict[str, Any]]] | None:
        vector = Vector(query_vector)
        with connect(self.settings.database_url) as connection:
            result = guarded_execute(
                connection,
                """
                SELECT answer, sources,
                    1 - (embedding::halfvec(2048) <=> %s::halfvec(2048))
                        AS similarity
                FROM semantic_cache
                WHERE scope = %s AND expires_at > now()
                ORDER BY embedding::halfvec(2048) <=> %s::halfvec(2048)
                LIMIT 1
                """,
                (vector, scope, vector),
            ).fetchone()
        if result is None:
            return None
        answer, sources, similarity = result
        if semantic_cache_hit(
            float(similarity),
            self.settings.semantic_cache_similarity_threshold,
        ):
            return str(answer), sources
        return None

    def store(
        self,
        question: str,
        answer: str,
        query_vector: list[float],
        sources: list[dict[str, Any]] | None = None,
        scope: str = ANSWER_CACHE_SCOPE,
    ) -> None:
        normalized_question = " ".join(question.casefold().split())
        vector = Vector(query_vector)
        with connect(self.settings.database_url) as connection:
            guarded_execute(
                connection,
                "DELETE FROM semantic_cache WHERE expires_at <= now()",
            )
            guarded_execute(
                connection,
                """
                INSERT INTO semantic_cache
                    (scope, question_key, question, answer, sources,
                    embedding, expires_at)
                VALUES
                    (%s, %s, %s, %s, %s, %s,
                     now() + (%s * interval '1 hour'))
                ON CONFLICT (scope, question_key) DO UPDATE SET
                    question = EXCLUDED.question,
                    answer = EXCLUDED.answer,
                    sources = EXCLUDED.sources,
                    embedding = EXCLUDED.embedding,
                    expires_at = EXCLUDED.expires_at
                """,
                (
                    scope,
                    normalized_question,
                    question,
                    answer,
                    Jsonb(sources or []),
                    vector,
                    self.settings.semantic_cache_ttl_hours,
                ),
            )


def _row_to_document(row: tuple[Any, ...], score_name: str) -> dict[str, Any]:
    document = {"id": row[0], "content": row[1], "metadata": row[2]}
    if len(row) > 3:
        document[score_name] = float(row[3])
    return document
