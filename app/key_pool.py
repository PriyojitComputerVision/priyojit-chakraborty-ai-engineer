"""Route OpenRouter requests across several API keys and count every request.

OpenRouter's free tier allows a fixed number of free-model requests per account
per UTC day (50 at the time of writing). Chat completions and embeddings share
that one counter, so the pool counts both: every outgoing request picks the key
with the most requests left and adds one to its count.

The local count is a lower bound (it starts at zero after a restart), so it is
periodically reconciled with OpenRouter's own figure from GET /api/v1/key
(`free_model_daily_requests`). A key that answers with the daily-limit 429 is
treated as used up until 00:00 UTC.
"""

import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx
import requests

logger = logging.getLogger(__name__)

KEY_STATUS_URL = "https://openrouter.ai/api/v1/key"
OPENROUTER_HOST = "openrouter.ai"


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
        KEY_STATUS_URL, headers={"Authorization": f"Bearer {key}"}, timeout=timeout
    )
    response.raise_for_status()
    counter = (response.json().get("data") or {}).get("free_model_daily_requests")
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
        fetch_status: Callable[[str], KeyStatus | None] | None = fetch_key_status,
        sync_interval_seconds: float = 120.0,
    ) -> None:
        self._states = [_KeyState(key=key, limit=per_key_limit) for key in keys]
        self._per_key_limit = per_key_limit
        self._fetch_status = fetch_status
        self._sync_interval = sync_interval_seconds
        self._day = _utc_today()
        self._lock = threading.Lock()
        self._syncing = False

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

    def acquire(self) -> str:
        """Pick the key with the most requests left and count one request on it.

        When every key is used up the least-used key is still returned: the
        request then fails with OpenRouter's 429, which the app reports as the
        daily limit, instead of failing in an unexplained way.
        """
        if not self._states:
            raise RuntimeError("No OpenRouter API keys are configured.")
        with self._lock:
            self._roll_over()
            state = max(self._states, key=lambda item: (item.remaining, -item.used))
            state.used += 1
            return state.key

    def mark_exhausted(self, key: str) -> None:
        with self._lock:
            self._roll_over()
            for state in self._states:
                if state.key == key:
                    state.used = max(state.used, state.limit)

    def usage(self) -> PoolUsage:
        with self._lock:
            self._roll_over()
            return PoolUsage(
                keys=len(self._states),
                limit=sum(state.limit for state in self._states),
                used=sum(min(state.used, state.limit) for state in self._states),
            )

    def sync(self, force: bool = False) -> None:
        """Reconcile local counts with OpenRouter's (blocking; network)."""
        if self._fetch_status is None:
            return
        now = time.monotonic()
        with self._lock:
            self._roll_over()
            due = [
                state.key
                for state in self._states
                if force or now - state.synced_at >= self._sync_interval or not state.synced_at
            ]
        for key in due:
            try:
                status = self._fetch_status(key)
            except (requests.RequestException, ValueError) as error:
                logger.warning("Could not read OpenRouter key usage: %s", type(error).__name__)
                continue
            with self._lock:
                for state in self._states:
                    if state.key == key:
                        state.synced_at = time.monotonic()
                        if status is not None:
                            state.limit = status.limit
                            # Requests in flight are counted locally first; never go down.
                            state.used = max(state.used, status.used)

    def sync_in_background(self) -> None:
        """Start a sync unless one is running or nothing is due."""
        if self._fetch_status is None:
            return
        with self._lock:
            if self._syncing:
                return
            now = time.monotonic()
            if all(
                state.synced_at and now - state.synced_at < self._sync_interval
                for state in self._states
            ):
                return
            self._syncing = True

        def run() -> None:
            try:
                self.sync()
            finally:
                with self._lock:
                    self._syncing = False

        threading.Thread(target=run, name="openrouter-key-sync", daemon=True).start()

    # httpx hooks for the chat model (ChatOpenAI / openai SDK) -----------------

    def _route(self, request: httpx.Request) -> None:
        if request.url.host == OPENROUTER_HOST:
            request.headers["Authorization"] = f"Bearer {self.acquire()}"

    def _note_response(self, response: httpx.Response, body: str) -> None:
        if response.status_code == 429 and "per-day" in body:
            authorization = response.request.headers.get("Authorization", "")
            self.mark_exhausted(authorization.removeprefix("Bearer "))

    def http_client(self, **kwargs: Any) -> httpx.Client:
        def on_response(response: httpx.Response) -> None:
            if response.status_code == 429:
                response.read()
                self._note_response(response, response.text)

        return httpx.Client(
            event_hooks={"request": [self._route], "response": [on_response]}, **kwargs
        )

    def http_async_client(self, **kwargs: Any) -> httpx.AsyncClient:
        async def on_request(request: httpx.Request) -> None:
            self._route(request)

        async def on_response(response: httpx.Response) -> None:
            if response.status_code == 429:
                await response.aread()
                self._note_response(response, response.text)

        return httpx.AsyncClient(
            event_hooks={"request": [on_request], "response": [on_response]}, **kwargs
        )


_pools: dict[tuple[tuple[str, ...], int, bool], KeyPool] = {}
_pools_lock = threading.Lock()


def get_key_pool(keys: Sequence[str], per_key_limit: int, sync: bool = True) -> KeyPool:
    """One shared pool per key set, so every request path counts against it."""
    identity = (tuple(keys), per_key_limit, sync)
    with _pools_lock:
        pool = _pools.get(identity)
        if pool is None:
            pool = KeyPool(keys, per_key_limit, fetch_key_status if sync else None)
            _pools[identity] = pool
        return pool


def clear_key_pools() -> None:
    with _pools_lock:
        _pools.clear()
