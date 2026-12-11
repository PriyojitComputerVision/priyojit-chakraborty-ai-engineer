"""LangSmith tracing setup.

LangChain/LangGraph trace to LangSmith on their own when LANGSMITH_TRACING=true
and LANGSMITH_API_KEY are in the process environment. On Render those are real
environment variables; locally they live in .env, which pydantic-settings reads
into Settings but never exports, so they are copied into os.environ here.

What is traced: the agent's runs (the redacted question, retrieved resume
passages and the answer). Every run carries the hashed session id as
`session_id`/`thread_id` metadata, so LangSmith shows one thread per chat
session; the raw session cookie value never leaves the app.

Tracing never gets in the way of an answer: at startup a background check
confirms LangSmith is reachable and the key is accepted. If not, tracing is
switched off process-wide (one warning in the log) and chat carries on.
Failures after that are handled by the LangSmith client's own background
uploader, which never raises into the request; its log noise is capped.
"""

import logging
import os
import threading
from pathlib import Path

import requests
from dotenv import dotenv_values

from app.settings import PROJECT_ROOT

logger = logging.getLogger(__name__)

TRACING_PREFIX = "LANGSMITH_"
DEFAULT_ENDPOINT = "https://api.smith.langchain.com"

_lock = threading.Lock()
_available: bool | None = None  # None = not checked yet (traces are attempted)


def export_tracing_environment(env_file: Path = PROJECT_ROOT / ".env") -> list[str]:
    """Copy LANGSMITH_* settings from .env into os.environ (real env vars win)."""
    if not env_file.is_file():
        return []
    exported = []
    for name, value in dotenv_values(env_file).items():
        if name.startswith(TRACING_PREFIX) and value and name not in os.environ:
            os.environ[name] = value
            exported.append(name)
    return exported


def tracing_enabled() -> bool:
    return os.environ.get("LANGSMITH_TRACING", "").strip().lower() == "true" and bool(
        os.environ.get("LANGSMITH_API_KEY", "").strip()
    )


def tracing_active() -> bool:
    """Configured, and not found broken by the startup check."""
    with _lock:
        return tracing_enabled() and _available is not False


def check_tracing_connection(timeout: float = 5.0) -> bool:
    """Is LangSmith reachable with this key? Turns tracing off if not."""
    global _available
    if not tracing_enabled():
        return False
    endpoint = os.environ.get("LANGSMITH_ENDPOINT", "").strip() or DEFAULT_ENDPOINT
    try:
        response = requests.get(
            f"{endpoint.rstrip('/')}/api/v1/sessions",
            params={"limit": 1},
            headers={"x-api-key": os.environ["LANGSMITH_API_KEY"].strip()},
            timeout=timeout,
        )
        ok = response.status_code < 400
        reason = f"HTTP {response.status_code}"
    except requests.RequestException as error:
        ok, reason = False, type(error).__name__
    with _lock:
        _available = ok
    if ok:
        logger.info("LangSmith tracing is on.")
    else:
        disable_tracing()
        logger.warning("LangSmith tracing is off for this run (%s); chat is unaffected.", reason)
    return ok


def disable_tracing() -> None:
    """Switch tracing off process-wide (LangSmith caches its env lookups)."""
    os.environ["LANGSMITH_TRACING"] = "false"
    try:
        from langsmith import utils as langsmith_utils

        langsmith_utils.get_env_var.cache_clear()
    except (ImportError, AttributeError):  # older/newer client: env change is enough
        pass


def start_tracing_check() -> None:
    if not tracing_enabled():
        return
    # The uploader retries on its own; keep its per-batch warnings out of the log.
    logging.getLogger("langsmith.client").setLevel(logging.ERROR)
    threading.Thread(target=check_tracing_connection, name="langsmith-check", daemon=True).start()


def reset_tracing_state() -> None:
    global _available
    with _lock:
        _available = None
    try:
        from langsmith import utils as langsmith_utils

        langsmith_utils.get_env_var.cache_clear()
    except (ImportError, AttributeError):
        pass
