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


def default_project() -> str | None:
    """The LangSmith project, when LANGSMITH_PROJECT is not set: "<agent id>-<environment>".

    The projects are named after the agent and where it runs (resume-production,
    resume-staging, resume-development, resume-local). Without a project, runs
    would go to LangSmith's "default" project instead.
    """
    if os.environ.get("LANGSMITH_PROJECT", "").strip():
        return None
    agent = os.environ.get("LANGSMITH_AGENT_ID", "").strip()
    environment = os.environ.get("LANGSMITH_AGENT_ENVIRONMENT", "").strip()
    if not agent or not environment:
        return None
    project = f"{agent}-{environment}"
    os.environ["LANGSMITH_PROJECT"] = project
    return project


def tracing_status() -> str:
    """For /api/health: "on", "off" (configured, but the startup check failed),
    "checking" (startup check not finished) or "not configured". Never the key."""
    if not tracing_enabled():
        with _lock:
            return "off" if _available is False else "not configured"
    with _lock:
        return "checking" if _available is None else ("on" if _available else "off")


def tracing_project() -> str:
    return os.environ.get("LANGSMITH_PROJECT", "").strip() or "default"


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
        logger.info("LangSmith tracing is on (project %s).", tracing_project())
    else:
        disable_tracing()
        logger.warning(
            "LangSmith tracing is off for this run (%s%s); chat is unaffected.",
            reason,
            ": check LANGSMITH_API_KEY" if reason in {"HTTP 401", "HTTP 403"} else "",
        )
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
        if os.environ.get("LANGSMITH_TRACING", "").strip().lower() == "true":
            logger.warning("LANGSMITH_TRACING is true but LANGSMITH_API_KEY is empty: no traces are sent.")
        return
    default_project()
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
