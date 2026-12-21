"""Keep the retrieval index in sync with the resume PDF.

Every chunk stores the SHA-256 of the PDF it came from. When the PDF on disk no
longer matches (or the index is empty), the old index and the semantic answer
cache are dropped and the resume is re-ingested. `replace_resume_chunks`
truncates and inserts in one transaction, so readers see either the old or the
new index, never a mix.

The per-request check is a file `stat`; the PDF is only re-hashed when its size
or modification time changes.
"""

import hashlib
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import psycopg

from app.settings import Settings
from app.sql_guard import guarded_execute

logger = logging.getLogger(__name__)

_sync_lock = threading.Lock()
_verified_fingerprint: tuple[str, int, int, str] | None = None

# How the resume is split (app.ingest). Each chunk stores CHUNKING, so the
# admin panel can tell an index cut with other settings; it is rebuilt only
# when a resume is uploaded (see ensure_index_current). About a third of a page
# per chunk: a citation highlights the passage that backs the claim, not half
# the page. app.retrieval.TOP_K (8) passages give the model about as much text
# as five 2000-character chunks did.
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 200
CHUNKING = f"{CHUNK_SIZE}/{CHUNK_OVERLAP}"


@dataclass(frozen=True)
class IndexStatus:
    pdf_sha256: str
    indexed_sha256: frozenset[str]
    chunk_count: int
    indexed_chunking: frozenset[str] = frozenset({CHUNKING})

    @property
    def is_current(self) -> bool:
        return (
            self.chunk_count > 0
            and self.indexed_sha256 == {self.pdf_sha256}
            and self.indexed_chunking == {CHUNKING}
        )


def pdf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fingerprint(settings: Settings) -> tuple[str, int, int, str]:
    stat = settings.resume_pdf_path.stat()
    return (
        str(settings.resume_pdf_path.resolve()),
        stat.st_size,
        stat.st_mtime_ns,
        settings.database_url,
    )


def read_index_status(settings: Settings) -> IndexStatus:
    with psycopg.connect(settings.database_url) as connection:
        exists = guarded_execute(
            connection, "SELECT to_regclass('resume_chunks') IS NOT NULL"
        ).fetchone()
        rows = (
            guarded_execute(
                connection,
                """
                SELECT metadata->>'document_sha256', metadata->>'chunking',
                count(*)
                FROM resume_chunks GROUP BY 1, 2
                """,
            ).fetchall()
            if exists and exists[0]
            else []
        )
    return IndexStatus(
        pdf_sha256=pdf_sha256(settings.resume_pdf_path),
        indexed_sha256=frozenset(digest for digest, _, _ in rows if digest),
        chunk_count=sum(count for _, _, count in rows),
        # Chunks indexed before CHUNKING was stored have none: "" never
        # matches.
        indexed_chunking=frozenset(chunking or "" for _, chunking, _ in rows),
    )


def _keep_existing_index(settings: Settings) -> bool:
    """True when the index already has chunks, which startup keeps even if
    they came from an earlier PDF or chunk size."""
    status = read_index_status(settings)
    if status.chunk_count == 0:
        logger.info("Search index is empty; building it from the resume PDF.")
        return False
    if not status.is_current:
        logger.info(
            "Search index has %d chunks from an earlier resume PDF or chunk "
            "size; keeping them (upload the resume in /admin to rebuild).",
            status.chunk_count,
        )
    return True


def _already_verified(
    settings: Settings,
    force: bool,
    fingerprint: tuple[str, int, int, str] | None = None,
) -> bool:
    """True when the resume and index on disk were already checked (never
    for a forced rebuild)."""
    if force:
        return False
    if fingerprint is None:
        fingerprint = _fingerprint(settings)
    return fingerprint == _verified_fingerprint


def _rebuild_index(settings: Settings) -> None:
    """Embed the resume again and drop answers cached from the old one."""
    from app.ingest import ingest_resume

    count = ingest_resume(settings)
    from app.retrieval import ANSWER_CACHE, clear_whole_resume_cache

    ANSWER_CACHE.clear()  # answers from the old PDF must not be served
    clear_whole_resume_cache()  # nor its chunks
    logger.info("Re-indexed %d resume chunks.", count)


def ensure_index_current(settings: Settings, force: bool = False) -> str:
    """Make sure the search index has chunks. Returns "current", "reindexed",
    or "skipped".

    At startup (``force=False``) existing chunks are kept as they are, even
    when they came from an earlier PDF or chunk size: the index is rebuilt only
    when it is empty. A resume uploaded in /admin rebuilds it with
    ``force=True``. Rebuilding embeds the whole resume, so restarts never pay
    for it."""
    global _verified_fingerprint
    if not settings.auto_reindex and not force:
        return "skipped"
    if not settings.resume_pdf_path.is_file():
        logger.warning("Resume PDF missing; cannot verify the index.")
        return "skipped"
    if _already_verified(settings, force):
        return "current"
    with _sync_lock:
        fingerprint = _fingerprint(settings)
        if _already_verified(settings, force, fingerprint):
            return "current"
        if not force and _keep_existing_index(settings):
            _verified_fingerprint = fingerprint
            return "current"
        if force:
            logger.info("Resume uploaded; rebuilding the search index.")
        _rebuild_index(settings)
        _verified_fingerprint = fingerprint
        return "reindexed"


def reset_index_sync_cache() -> None:
    global _verified_fingerprint
    with _sync_lock:
        _verified_fingerprint = None
