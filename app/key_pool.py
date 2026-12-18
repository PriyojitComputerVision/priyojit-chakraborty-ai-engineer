"""Route OpenRouter requests across several API keys and count every request.

OpenRouter's free tier allows a fixed number of free-model requests per account
per UTC day (50 at the time of writing). Chat completions and embeddings share
that one counter, so the pool counts both: every outgoing request picks the key
with the most requests left and adds one to its count.

Counts are kept in PostgreSQL (app.usage_store) once the app enables it at
startup, so a restart or a new deployment carries on from today's figure, and a
new UTC day starts from zero at 00:00 UTC. They are also reconciled with
OpenRouter's own figure from GET /api/v1/key (`free_model_daily_requests`) when
it is available. A key that answers with the daily-limit 429 is treated as used
up until 00:00 UTC.

Each key also allows only so many requests a minute (20 on OpenRouter's free
tier, OPENROUTER_KEY_REQUESTS_PER_MINUTE). The pool keeps a sliding one-minute
window of what it sent on each key and never sends a key over it: when every
key is at its limit, the request waits (sleeping, never failing) until the
first slot frees, so the chat queue's workers simply slow down to what the keys
allow instead of collecting 429s. The wait is capped (MAX_RATE_WAIT_SECONDS);
past it the request goes anyway and OpenRouter's answer decides.

Any 429 is retried at once on the next key (the chat model's transport and the
embeddings both do this), so a visitor only sees an error when every key
refuses: a per-day 429 retires the key until 00:00 UTC, a per-minute one rests
it for RATE_LIMIT_COOLDOWN_SECONDS.
"""

import asyncio
import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx
import psycopg
import requests

from app import call_tally
from app.usage_store import PendingUsage, UsageStore, key_digest

logger = logging.getLogger(__name__)

KEY_STATUS_URL = "https://openrouter.ai/api/v1/key"
OPENROUTER_HOST = "openrouter.ai"
RATE_LIMIT_COOLDOWN_SECONDS = 60.0
RATE_WINDOW_SECONDS = 60.0  # the per-minute limit is a sliding minute
MAX_RATE_WAIT_SECONDS = 90.0  # longest a request waits for a free key


def is_daily_limit_body(body: str) -> bool:
    """OpenRouter's free-tier daily cap ("free-models-per-day"), not a
    per-minute limit.
    """
    return "per-day" in body


def _utc_today() -> date:
    return datetime.now(UTC).date()


@dataclass
class KeyStatus:
    used: int
    limit: int


@dataclass
class _KeyState:
    key: str
    limit: int
    used: int = 0
    synced_at: float = 0.0

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


@dataclass(frozen=True)
class PoolUsage:
    keys: int
    limit: int
    used: int

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


def fetch_key_status(key: str, timeout: float = 10.0) -> KeyStatus | None:
    """OpenRouter's own count of today's free-model requests for this key."""
    response = requests.get(
        KEY_STATUS_URL,
        headers={"Authorization": f"Bearer {key}"},
        timeout=timeout,
    )
    response.raise_for_status()
    counter = (response.json().get("data") or {}).get(
        "free_model_daily_requests"
    )
    if not isinstance(counter, dict):
        return None
    used, limit = counter.get("used"), counter.get("limit")
    if not isinstance(used, int) or not isinstance(limit, int) or limit <= 0:
        return None
    return KeyStatus(used=max(0, used), limit=limit)


class KeyPool:
    def __init__(
        self,
        keys: Sequence[str],
        per_key_limit: int,
        fetch_status: Callable[[str], KeyStatus | None]
        | None = fetch_key_status,
        sync_interval_seconds: float = 120.0,
        store: UsageStore | None = None,
        flush_delay_seconds: float = 3.0,
        per_minute: int | None = None,
    ) -> None:
        self._states = [
            _KeyState(key=key, limit=per_key_limit) for key in keys
        ]
        self._per_key_limit = per_key_limit
        self._fetch_status = fetch_status
        self._sync_interval = sync_interval_seconds
        self._day = _utc_today()
        self._lock = threading.Lock()
        self._syncing = False
        self._store = store
        self._flush_delay = flush_delay_seconds
        self._loaded_day: date | None = None
        self._flushing = False
        # (day, key) -> [requests since the last write, floor]
        self._pending: dict[tuple[date, str], list[int]] = {}
        self._resting_until: dict[str, float] = {}  # key -> monotonic time
        self._per_minute = per_minute  # None: no per-minute limit
        self._recent: dict[
            str, deque[float]
        ] = {}  # key -> send times, last minute

    def __len__(self) -> int:
        return len(self._states)

    @property
    def keys(self) -> list[str]:
        return [state.key for state in self._states]

    def _roll_over(self) -> None:
        today = _utc_today()
        if today != self._day:
            self._day = today
            for state in self._states:
                state.used = 0
                state.limit = self._per_key_limit
                state.synced_at = 0.0

    def _free_in(self, key: str, now: float) -> float:
        """Seconds until this key may send again: 0 when it can send now."""
        wait = max(0.0, self._resting_until.get(key, 0.0) - now)
        if self._per_minute:
            recent = self._recent.setdefault(key, deque())
            while recent and recent[0] <= now - RATE_WINDOW_SECONDS:
                recent.popleft()
            if len(recent) >= self._per_minute:
                wait = max(wait, recent[0] + RATE_WINDOW_SECONDS - now)
        return wait

    def _rank(
        self, item: _KeyState, now: float
    ) -> tuple[bool, bool, int, int]:
        """Preference order for a key: calls left, not resting after a 429,
        most left, least used."""
        resting_until = self._resting_until.get(item.key, 0.0)
        return (
            item.remaining > 0,
            resting_until <= now,
            item.remaining,
            -item.used,
        )

    def _choose(
        self, now: float, force: bool
    ) -> tuple[_KeyState | None, float]:
        """The key to send with now, or None and the seconds until one frees
        up. Call with the lock held."""
        live = [item for item in self._states if item.remaining > 0]
        ready = [item for item in live if self._free_in(item.key, now) == 0.0]
        if live and not ready and not force:
            return None, min(self._free_in(item.key, now) for item in live)
        state = max(
            ready or self._states, key=lambda item: self._rank(item, now)
        )
        return state, 0.0

    def try_acquire(
        self, kind: str = "model", force: bool = False
    ) -> tuple[str | None, float]:
        """A key that may send now, counted, and 0.0; or None and the seconds
        until the first key frees up (every key at its per-minute limit).

        When every key is used up for the day the least-used key is still
        returned: the request then fails with OpenRouter's 429, which the app
        reports as the daily limit, instead of failing in an unexplained way.
        ``force`` skips the per-minute wait (the caller waited long enough).
        """
        if not self._states:
            raise RuntimeError("No OpenRouter API keys are configured.")
        with self._lock:
            self._roll_over()
            now = time.monotonic()
            state, wait = self._choose(now, force)
            if state is None:
                return None, wait
            state.used += 1
            self._recent.setdefault(state.key, deque()).append(now)
            self._note_pending(state, delta=1)
        call_tally.record(kind)  # the answer's own tally (thought process)
        self._flush_soon()
        return state.key, 0.0

    def acquire(
        self, kind: str = "model", max_wait: float = MAX_RATE_WAIT_SECONDS
    ) -> str:
        """The best key, counted; waits (blocking) while every key is at its
        per-minute limit. For worker threads; async code uses acquire_async."""
        deadline = time.monotonic() + max_wait
        while True:
            left = deadline - time.monotonic()
            key, wait = self.try_acquire(kind, force=left <= 0)
            if key is not None:
                return key
            pause = min(wait, left) + 0.05
            call_tally.record_wait(pause)
            logger.info(
                "Every OpenRouter key is at its per-minute limit; waiting "
                "%.1fs.",
                pause,
            )
            time.sleep(pause)

    async def acquire_async(
        self, kind: str = "model", max_wait: float = MAX_RATE_WAIT_SECONDS
    ) -> str:
        deadline = time.monotonic() + max_wait
        while True:
            left = deadline - time.monotonic()
            key, wait = self.try_acquire(kind, force=left <= 0)
            if key is not None:
                return key
            pause = min(wait, left) + 0.05
            call_tally.record_wait(pause)
            logger.info(
                "Every OpenRouter key is at its per-minute limit; waiting "
                "%.1fs.",
                pause,
            )
            await asyncio.sleep(pause)

    def mark_exhausted(self, key: str) -> None:
        with self._lock:
            self._roll_over()
            for state in self._states:
                if state.key == key:
                    state.used = max(state.used, state.limit)
                    self._note_pending(state)
        self._flush_soon()

    def rest(
        self, key: str, seconds: float = RATE_LIMIT_COOLDOWN_SECONDS
    ) -> None:
        """A per-minute 429: prefer the other keys for a while."""
        with self._lock:
            self._resting_until[key] = time.monotonic() + seconds

    def note_rate_limited(self, key: str, body: str) -> None:
        if is_daily_limit_body(body):
            self.mark_exhausted(key)
        else:
            self.rest(key)

    def mark_all_exhausted(self) -> None:
        """OpenRouter refused every key: all used up until 00:00 UTC."""
        with self._lock:
            self._roll_over()
            for state in self._states:
                state.used = max(state.used, state.limit)
                self._note_pending(state)
        self._flush_soon()

    def usage(self) -> PoolUsage:
        with self._lock:
            self._roll_over()
            return PoolUsage(
                keys=len(self._states),
                limit=sum(state.limit for state in self._states),
                used=sum(
                    min(state.used, state.limit) for state in self._states
                ),
            )

    def sync(self, force: bool = False) -> None:
        """Reconcile local counts with OpenRouter's (blocking; network)."""
        if self._fetch_status is None:
            return
        for key in self._keys_due(force):
            try:
                status = self._fetch_status(key)
            except (requests.RequestException, ValueError) as error:
                logger.warning(
                    "Could not read OpenRouter key usage: %s",
                    type(error).__name__,
                )
                continue
            self._apply_status(key, status)
        self._flush_soon()

    def _keys_due(self, force: bool) -> list[str]:
        """The keys whose usage has not been read within the interval."""
        now = time.monotonic()
        with self._lock:
            self._roll_over()
            return [
                state.key
                for state in self._states
                if force
                or now - state.synced_at >= self._sync_interval
                or not state.synced_at
            ]

    def _apply_status(self, key: str, status: KeyStatus | None) -> None:
        """Take OpenRouter's limit and usage for one key (None: unknown)."""
        with self._lock:
            for state in self._states:
                if state.key != key:
                    continue
                state.synced_at = time.monotonic()
                if status is not None:
                    state.limit = status.limit
                    # Requests in flight are counted locally first; never
                    # go down.
                    state.used = max(state.used, status.used)
                    self._note_pending(state)

    def sync_in_background(self) -> None:
        """Start a sync unless one is running or nothing is due: today's stored
        counts (after a restart or 00:00 UTC) and OpenRouter's own figures."""
        with self._lock:
            if self._syncing:
                return
            now = time.monotonic()
            load_due = (
                self._store is not None and self._loaded_day != _utc_today()
            )
            sync_due = self._fetch_status is not None and not all(
                state.synced_at and now - state.synced_at < self._sync_interval
                for state in self._states
            )
            if not load_due and not sync_due:
                return
            self._syncing = True

        def run() -> None:
            try:
                if load_due:
                    self.load_persisted()
                if sync_due:
                    self.sync()
            finally:
                with self._lock:
                    self._syncing = False

        threading.Thread(
            target=run, name="openrouter-key-sync", daemon=True
        ).start()

    # Persistence (PostgreSQL)
    # -------------------------------------------------

    def attach_store(self, store: UsageStore | None) -> None:
        with self._lock:
            self._store = store
            self._loaded_day = None

    def _note_pending(self, state: _KeyState, delta: int = 0) -> None:
        """Record a change to write (call with the lock held)."""
        if self._store is None:
            return
        entry = self._pending.setdefault((self._day, state.key), [0, 0])
        entry[0] += delta
        entry[1] = max(
            entry[1], min(state.used, state.limit) if delta == 0 else 0
        )

    def load_persisted(self) -> None:
        """Start from today's stored counts (blocking; database)."""
        store = self._store
        if store is None:
            return
        day = _utc_today()
        try:
            stored = store.load(day)
        except psycopg.Error as error:
            logger.warning(
                "Could not read stored OpenRouter usage: %s",
                type(error).__name__,
            )
            return
        with self._lock:
            self._roll_over()
            if self._day != day:
                return
            for state in self._states:
                used = stored.get(key_digest(state.key), 0)
                # Requests not written yet are already in state.used.
                pending = self._pending.get((day, state.key), [0, 0])[0]
                state.used = max(state.used, used + pending)
            self._loaded_day = day

    def flush(self) -> None:
        """Write pending counts now (blocking; database)."""
        store = self._store
        with self._lock:
            pending, self._pending = self._pending, {}
            limits = {state.key: state.limit for state in self._states}
        if store is None or not pending:
            return
        items = [
            PendingUsage(
                day,
                key_digest(key),
                delta,
                floor,
                limits.get(key, self._per_key_limit),
            )
            for (day, key), (delta, floor) in pending.items()
        ]
        try:
            totals = store.add(items)
        except psycopg.Error as error:
            logger.warning(
                "Could not store OpenRouter usage: %s", type(error).__name__
            )
            with self._lock:  # keep the counts for the next attempt
                for (day, key), (delta, floor) in pending.items():
                    entry = self._pending.setdefault((day, key), [0, 0])
                    entry[0] += delta
                    entry[1] = max(entry[1], floor)
            return
        with self._lock:
            for state in self._states:
                total = totals.get((self._day, key_digest(state.key)))
                if total is not None:
                    # Another instance may have counted too: take the larger.
                    state.used = max(state.used, total)

    def _flush_soon(self) -> None:
        """Write pending counts from a background thread after a short delay,
        batching the requests of one answer into one write."""
        with self._lock:
            if self._store is None or self._flushing or not self._pending:
                return
            self._flushing = True

        def run() -> None:
            try:
                time.sleep(self._flush_delay)
                self.flush()
            finally:
                with self._lock:
                    self._flushing = False
                    again = bool(self._pending)
                if again:
                    self._flush_soon()

        threading.Thread(
            target=run, name="openrouter-usage-flush", daemon=True
        ).start()

    # httpx transports for the chat model (ChatOpenAI / openai SDK) -----------

    def http_client(
        self, transport: httpx.BaseTransport | None = None, **kwargs: Any
    ) -> httpx.Client:
        inner = transport or httpx.HTTPTransport()
        return httpx.Client(
            transport=_RotatingTransport(self, inner), **kwargs
        )

    def http_async_client(
        self, transport: httpx.AsyncBaseTransport | None = None, **kwargs: Any
    ) -> httpx.AsyncClient:
        inner = transport or httpx.AsyncHTTPTransport()
        return httpx.AsyncClient(
            transport=_AsyncRotatingTransport(self, inner), **kwargs
        )


def _key_of(request: httpx.Request) -> str:
    return request.headers.get("Authorization", "").removeprefix("Bearer ")


class _RotatingTransport(httpx.BaseTransport):
    """Each OpenRouter request gets the pool's best key; a 429 is retried at
    once on the next key, so one rate-limited key never fails a visitor's
    question."""

    def __init__(self, pool: KeyPool, inner: httpx.BaseTransport) -> None:
        self.pool = pool
        self.inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != OPENROUTER_HOST:
            return self.inner.handle_request(request)
        attempts = max(1, len(self.pool))
        for attempt in range(attempts):
            kind = "model" if attempt == 0 else "key_switch"
            request.headers["Authorization"] = (
                f"Bearer {self.pool.acquire(kind)}"
            )
            response = self.inner.handle_request(request)
            if response.status_code != 429:
                return response
            response.read()
            self.pool.note_rate_limited(_key_of(request), response.text)
            if attempt == attempts - 1:
                return response
            response.close()
            logger.info(
                "OpenRouter key rate-limited (429); retrying on the next key."
            )
        raise AssertionError("unreachable")

    def close(self) -> None:
        self.inner.close()


class _AsyncRotatingTransport(httpx.AsyncBaseTransport):
    def __init__(self, pool: KeyPool, inner: httpx.AsyncBaseTransport) -> None:
        self.pool = pool
        self.inner = inner

    async def handle_async_request(
        self, request: httpx.Request
    ) -> httpx.Response:
        if request.url.host != OPENROUTER_HOST:
            return await self.inner.handle_async_request(request)
        attempts = max(1, len(self.pool))
        for attempt in range(attempts):
            kind = "model" if attempt == 0 else "key_switch"
            request.headers["Authorization"] = (
                f"Bearer {await self.pool.acquire_async(kind)}"
            )
            response = await self.inner.handle_async_request(request)
            if response.status_code != 429:
                return response
            await response.aread()
            self.pool.note_rate_limited(_key_of(request), response.text)
            if attempt == attempts - 1:
                return response
            await response.aclose()
            logger.info(
                "OpenRouter key rate-limited (429); retrying on the next key."
            )
        raise AssertionError("unreachable")

    async def aclose(self) -> None:
        await self.inner.aclose()


_pools: dict[tuple[tuple[str, ...], int, bool, int | None], KeyPool] = {}
_pools_lock = threading.Lock()
_store: UsageStore | None = None


def enable_persistence(store: UsageStore) -> None:
    """Keep every pool's counts in PostgreSQL (called once at startup)."""
    global _store
    with _pools_lock:
        _store = store
        pools = list(_pools.values())
    for pool in pools:
        pool.attach_store(store)
        pool.load_persisted()


def flush_all() -> None:
    """Write every pool's pending counts (shutdown)."""
    with _pools_lock:
        pools = list(_pools.values())
    for pool in pools:
        pool.flush()


def mark_all_pools_exhausted() -> None:
    with _pools_lock:
        pools = list(_pools.values())
    for pool in pools:
        pool.mark_all_exhausted()


def get_key_pool(
    keys: Sequence[str],
    per_key_limit: int,
    sync: bool = True,
    per_minute: int | None = None,
) -> KeyPool:
    """One shared pool per key set, so every request path counts against it."""
    identity = (tuple(keys), per_key_limit, sync, per_minute)
    with _pools_lock:
        pool = _pools.get(identity)
        if pool is None:
            pool = KeyPool(
                keys,
                per_key_limit,
                fetch_key_status if sync else None,
                store=_store,
                per_minute=per_minute,
            )
            _pools[identity] = pool
        return pool


def clear_key_pools() -> None:
    global _store
    with _pools_lock:
        _pools.clear()
        _store = None
