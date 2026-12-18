"""Count the OpenRouter requests behind one answer, at every level.

The key pool records every request it sends (it is the only way out to
OpenRouter), labelled by kind: embeddings, model calls, the conversation
summariser, revisions of a draft, tenacity retries and immediate retries on
another key after a 429. The chat job starts a tally per question; the agent's
thought process then shows what the answer cost, and the site-wide daily
counter (stored in PostgreSQL) moves by the same amount.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_tally: ContextVar[dict[str, int] | None] = ContextVar(
    "llm_call_tally", default=None
)
_phase: ContextVar[str | None] = ContextVar("llm_call_phase", default=None)
_lock = threading.Lock()

LABELS = {
    "embedding": ("embedding", "embeddings"),
    "model": ("model call", "model calls"),
    "summary": ("summary", "summaries"),
    "revision": ("revision", "revisions"),
    "retry": ("retry", "retries"),
    "key_switch": ("retry on another key", "retries on another key"),
}


def start() -> dict[str, int]:
    """A fresh tally for the current question (task or thread context)."""
    tally: dict[str, int] = {}
    _tally.set(tally)
    return tally


def record(kind: str) -> None:
    tally = _tally.get()
    if tally is None:
        return
    kind = _phase.get() or kind
    with _lock:
        tally[kind] = tally.get(kind, 0) + 1


@contextmanager
def phase(name: str) -> Iterator[None]:
    """Label the requests made inside the block (summary, revision, retry)."""
    token = _phase.set(name)
    try:
        yield
    finally:
        _phase.reset(token)


def snapshot() -> tuple[dict[str, int] | None, str | None]:
    """The current tally and phase, to carry into another thread or task."""
    return _tally.get(), _phase.get()


def restore(tally: dict[str, int] | None, phase_name: str | None) -> None:
    _tally.set(tally)
    _phase.set(phase_name)


WAIT_KEY = "_waited_ms"  # time spent waiting for a free key; not a request


def record_wait(seconds: float) -> None:
    """Time this answer waited because every key hit its per-minute limit."""
    tally = _tally.get()
    if tally is None:
        return
    with _lock:
        tally[WAIT_KEY] = tally.get(WAIT_KEY, 0) + round(seconds * 1000)


def total(tally: dict[str, int]) -> int:
    return sum(value for kind, value in tally.items() if kind != WAIT_KEY)


def describe(tally: dict[str, int]) -> str:
    """For example "This answer used 4 free-model requests: 1 embedding, 2
    model calls, 1 retry on another key." (empty when nothing was sent)."""
    count = total(tally)
    if not count:
        return ""
    parts = []
    for kind, (one, many) in LABELS.items():
        value = tally.get(kind, 0)
        if value:
            parts.append(f"{value} {one if value == 1 else many}")
    noun = "request" if count == 1 else "requests"
    text = f"This answer used {count} free-model {noun}: {', '.join(parts)}."
    waited = round(tally.get(WAIT_KEY, 0) / 1000)
    if waited:
        text += (
            f" It waited {waited}s for a free key, as each key allows only "
            "so many requests a minute."
        )
    return text
