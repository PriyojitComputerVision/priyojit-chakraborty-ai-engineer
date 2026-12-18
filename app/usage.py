"""Site-wide daily LLM budget.

The budget is OpenRouter's own: each configured key may make a fixed number of
free-model requests per UTC day (50), and chat completions and embeddings both
count. With three keys that is 150 requests a day, capped further by
OPENROUTER_DAILY_MAX_CALLS. The key pool (app.key_pool) counts every request as
it is sent and reconciles with OpenRouter's figures, so the count on the admin
panel (admin-only) moves with real usage, not just with questions asked. The
counts are stored in PostgreSQL per UTC day (app.usage_store), so deployments
don't reset them, and the next day starts from zero at 00:00 UTC.

Two signals shut the chatbot down until OpenRouter's reset at 00:00 UTC
(5:30 AM IST): the pool has no requests left, or OpenRouter answers with its
daily-limit 429 on every key.

Visitors see the reset time in their own time zone (from the browser) and in
IST.
"""

import threading
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

from pydantic import BaseModel

from app.key_pool import KeyPool, get_key_pool, mark_all_pools_exhausted
from app.settings import Settings

# India has no daylight saving time, so a fixed offset is exact (and needs no
# tz database, which Windows lacks without the tzdata package).
IST = timezone(timedelta(hours=5, minutes=30), "IST")
DAILY_LIMIT_MESSAGE = (
    "Today's LLM limit for this assistant has been exceeded, so the chatbot "
    "is "
    "paused until {reset}. Please contact Priyojit directly for any details."
)

_lock = threading.Lock()
_provider_exhausted_on: date | None = None


class DailyUsage(BaseModel):
    limit: int
    used: int
    remaining: int
    available: bool
    keys: int = 0
    resets_at: str = ""  # ISO 8601 with +05:30 offset
    resets_at_label: str = ""  # e.g. "12:00 AM IST, 11 Dec"


def _now() -> datetime:
    return datetime.now(UTC)


def _today() -> date:
    """OpenRouter's day (UTC): used for the provider-exhausted flag."""
    return _now().date()


def ist_today(now: datetime | None = None) -> date:
    """The site counter's day, in India Standard Time."""
    return (now or _now()).astimezone(IST).date()


def next_site_reset(now: datetime | None = None) -> datetime:
    """Next 12:00 AM IST."""
    tomorrow = ist_today(now) + timedelta(days=1)
    return datetime.combine(tomorrow, time(0, 0), tzinfo=IST)


def next_provider_reset(now: datetime | None = None) -> datetime:
    """Next 00:00 UTC (5:30 AM IST), when OpenRouter's free quota refills."""
    current = now or _now()
    tomorrow = current.astimezone(UTC).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time(0, 0), tzinfo=UTC).astimezone(IST)


def format_ist(moment: datetime) -> str:
    local = moment.astimezone(IST)
    return f"{local:%I:%M %p}".lstrip("0") + f" IST, {local.day} {local:%b}"


def current_reset(now: datetime | None = None) -> datetime:
    """The budget is OpenRouter's, so it refills at 00:00 UTC (5:30 AM IST)."""
    return next_provider_reset(now)


def daily_limit_message(now: datetime | None = None) -> str:
    return DAILY_LIMIT_MESSAGE.format(reset=format_ist(current_reset(now)))


def mark_provider_exhausted() -> None:
    global _provider_exhausted_on
    with _lock:
        _provider_exhausted_on = _today()
    # Stored with the key counts, so it survives a restart until 00:00 UTC.
    mark_all_pools_exhausted()


def provider_exhausted() -> bool:
    with _lock:
        return _provider_exhausted_on == _today()


def reset_provider_exhausted() -> None:
    global _provider_exhausted_on
    with _lock:
        _provider_exhausted_on = None


def key_pool(settings: Settings) -> KeyPool | None:
    keys = settings.openrouter_api_keys
    if not keys:
        return None
    return get_key_pool(
        keys,
        settings.openrouter_key_daily_requests,
        settings.openrouter_key_usage_sync,
        per_minute=settings.openrouter_key_requests_per_minute,
    )


def chat_model_routing(settings: Settings) -> dict[str, Any]:
    """ChatOpenAI kwargs that send every chat request through the key pool."""
    pool = key_pool(settings)
    if pool is None:
        return {"api_key": "missing-openrouter-key"}  # fails with a clear 401
    timeout = settings.openrouter_timeout_seconds
    return {
        "api_key": pool.keys[0],  # replaced per request by the pool's hook
        "http_client": pool.http_client(timeout=timeout),
        "http_async_client": pool.http_async_client(timeout=timeout),
    }


def daily_usage(settings: Settings) -> DailyUsage:
    """OpenRouter requests (chat + embeddings) left today across keys 1-3,
    capped at OPENROUTER_DAILY_MAX_CALLS."""
    pool = key_pool(settings)
    limit = settings.openrouter_daily_max_calls
    used = 0
    keys = 0
    if pool is not None:
        pool.sync_in_background()
        pool_usage = pool.usage()
        keys = pool_usage.keys
        limit = min(limit, pool_usage.limit)
        used = min(pool_usage.used, limit)
    if provider_exhausted():
        used = limit
    remaining = max(0, limit - used)
    reset = current_reset()
    return DailyUsage(
        limit=limit,
        used=used,
        remaining=remaining,
        available=remaining > 0,
        keys=keys,
        resets_at=reset.isoformat(),
        resets_at_label=format_ist(reset),
    )


def is_daily_limit_error(error: BaseException) -> bool:
    """True for OpenRouter's 429, from either requests (embeddings) or openai
    (chat).
    """
    response = getattr(error, "response", None)
    status_code = getattr(response, "status_code", None) or getattr(
        error, "status_code", None
    )
    return status_code == 429
