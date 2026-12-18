"""Retries for transient failures (tenacity), at the model and tool level.

Only failures that a second try can fix are retried: connection drops and
timeouts, 5xx replies, and rate-limit 429s after every key was tried (the key
pool already moves a 429 to the next key at once). OpenRouter's daily-limit 429
is never retried: it lasts until 00:00 UTC and each try would spend a request.

Attempts are few and the waits short (exponential with jitter, at most a few
seconds), so a visitor waits a little longer instead of seeing an error.
"""

import logging
from typing import Any

import httpx
import openai
import psycopg
import requests
from langchain.agents.middleware import AgentMiddleware
from tenacity import (
    AsyncRetrying,
    Retrying,
    before_sleep_log,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from app import call_tally
from app.key_pool import is_daily_limit_body

logger = logging.getLogger(__name__)

TRANSIENT_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504})


def _status_and_body(error: BaseException) -> tuple[int | None, str]:
    response = getattr(error, "response", None)
    status = getattr(error, "status_code", None) or getattr(
        response, "status_code", None
    )
    try:
        body = response.text if response is not None else ""
    except (httpx.ResponseNotRead, httpx.StreamError, UnicodeDecodeError):
        body = ""  # a streamed body that was never read
    return status, f"{body} {error}"


def is_daily_limit(error: BaseException) -> bool:
    status, body = _status_and_body(error)
    return status == 429 and is_daily_limit_body(body)


def is_transient(error: BaseException) -> bool:
    """Worth one more try? Never for the daily limit or for our own mistakes
    (4xx).
    """
    if is_daily_limit(error):
        return False
    if isinstance(
        error,
        (
            openai.APIConnectionError,  # includes APITimeoutError
            httpx.TransportError,
            requests.ConnectionError,
            requests.Timeout,
            psycopg.OperationalError,
        ),
    ):
        return True
    status, _ = _status_and_body(error)
    return isinstance(status, int) and status in TRANSIENT_STATUS


def _policy(attempts: int, max_wait: float) -> dict[str, Any]:
    return {
        "stop": stop_after_attempt(max(1, attempts)),
        "wait": wait_exponential_jitter(multiplier=0.5, max=max_wait),
        "retry": retry_if_exception(is_transient),
        "before_sleep": before_sleep_log(logger, logging.WARNING),
        "reraise": True,
    }


def retrying(attempts: int, max_wait: float = 4.0) -> Retrying:
    return Retrying(**_policy(attempts, max_wait))


def async_retrying(attempts: int, max_wait: float = 4.0) -> AsyncRetrying:
    return AsyncRetrying(**_policy(attempts, max_wait))


class ModelRetryMiddleware(AgentMiddleware):
    """Model level: retry a model call that failed for a transient reason."""

    def __init__(self, attempts: int = 2, max_wait: float = 4.0) -> None:
        super().__init__()
        self.attempts = attempts
        self.max_wait = max_wait

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        for attempt in retrying(self.attempts, self.max_wait):
            with attempt, _retry_phase(attempt.retry_state.attempt_number):
                return handler(request)
        raise AssertionError(
            "unreachable"
        )  # reraise=True raises the last error

    async def awrap_model_call(self, request: Any, handler: Any) -> Any:
        async for attempt in async_retrying(self.attempts, self.max_wait):
            with attempt, _retry_phase(attempt.retry_state.attempt_number):
                return await handler(request)
        raise AssertionError("unreachable")


def _retry_phase(attempt_number: int) -> Any:
    """Requests of a second or later attempt count as retries in the tally."""
    from contextlib import nullcontext

    return call_tally.phase("retry") if attempt_number > 1 else nullcontext()
