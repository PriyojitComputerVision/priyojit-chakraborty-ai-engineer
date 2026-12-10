"""Site-wide daily LLM budget.

Two signals shut the chatbot down:

* the app's own counter of model-backed turns reaches OPENROUTER_DAILY_MAX_CALLS
  (default 50). This counter is per India Standard Time day and resets at
  12:00 AM IST;
* OpenRouter answers with its free-tier daily-limit 429 (its cap counts every
  embedding and chat request, so it can arrive first). OpenRouter resets at
  00:00 UTC, which is 5:30 AM IST, so that pause lasts until then.

Visitors always see the reset time in IST.
"""

import threading
from datetime import UTC, date, datetime, time, timedelta, timezone

import psycopg
from pydantic import BaseModel

from app.settings import Settings
from app.sql_guard import guarded_execute

# India has no daylight saving time, so a fixed offset is exact (and needs no
# tz database, which Windows lacks without the tzdata package).
IST = timezone(timedelta(hours=5, minutes=30), "IST")
DAILY_LIMIT_MESSAGE = (
    "Today's LLM limit for this assistant has been exceeded, so the chatbot is "
    "paused until {reset}. Please contact Priyojit directly for any details."
)

_lock = threading.Lock()
_provider_exhausted_on: date | None = None


class DailyUsage(BaseModel):
    limit: int
    used: int
    remaining: int
    available: bool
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
    return next_provider_reset(now) if provider_exhausted() else next_site_reset(now)


def daily_limit_message(now: datetime | None = None) -> str:
    return DAILY_LIMIT_MESSAGE.format(reset=format_ist(current_reset(now)))


def mark_provider_exhausted() -> None:
    global _provider_exhausted_on
    with _lock:
        _provider_exhausted_on = _today()


def provider_exhausted() -> bool:
    with _lock:
        return _provider_exhausted_on == _today()


def reset_provider_exhausted() -> None:
    global _provider_exhausted_on
    with _lock:
        _provider_exhausted_on = None


def daily_calls_used(database_url: str, day: date | None = None) -> int:
    with psycopg.connect(database_url) as connection:
        exists = guarded_execute(
            connection, "SELECT to_regclass('daily_call_usage') IS NOT NULL"
        ).fetchone()
        if not exists or not exists[0]:
            return 0
        row = guarded_execute(
            connection,
            "SELECT calls FROM daily_call_usage WHERE usage_date = %s",
            (day or ist_today(),),
        ).fetchone()
    return int(row[0]) if row else 0


def daily_usage(settings: Settings) -> DailyUsage:
    limit = settings.openrouter_daily_max_calls
    try:
        used = min(daily_calls_used(settings.database_url), limit)
    except psycopg.Error:
        used = 0
    if provider_exhausted():
        used = limit
    remaining = max(0, limit - used)
    reset = current_reset()
    return DailyUsage(
        limit=limit,
        used=used,
        remaining=remaining,
        available=remaining > 0,
        resets_at=reset.isoformat(),
        resets_at_label=format_ist(reset),
    )


def is_daily_limit_error(error: BaseException) -> bool:
    """True for OpenRouter's 429, from either requests (embeddings) or openai (chat)."""
    response = getattr(error, "response", None)
    status_code = getattr(response, "status_code", None) or getattr(error, "status_code", None)
    return status_code == 429
