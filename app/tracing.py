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
import re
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


def export_tracing_environment(
    env_file: Path = PROJECT_ROOT / ".env",
) -> list[str]:
    """Copy LANGSMITH_* settings from .env into os.environ (real env vars win),
    then tidy them and pick the project, before LangSmith reads (and caches)
    them."""
    exported = []
    if env_file.is_file():
        for name, value in dotenv_values(env_file).items():
            if (
                name.startswith(TRACING_PREFIX)
                and value
                and name not in os.environ
            ):
                os.environ[name] = value
                exported.append(name)
    normalize_tracing_environment()
    return exported


def _clean(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def normalize_tracing_environment() -> None:
    """Trim spaces, newlines and wrapping quotes from LANGSMITH_* values.

    A key pasted into a dashboard with a trailing space or quotes passed the
    startup check (which trimmed it) while the LangSmith client sent it as is,
    so every upload was rejected. Both now use the same, clean value.

    The destination is settled here too, before the client reads (and caches)
    it: see :func:`resolve_destination`.
    """
    for name in [key for key in os.environ if key.startswith(TRACING_PREFIX)]:
        cleaned = _clean(os.environ[name])
        if cleaned != os.environ[name]:
            os.environ[name] = cleaned
    endpoint = os.environ.get("LANGSMITH_ENDPOINT", "")
    if endpoint.endswith("/"):
        os.environ["LANGSMITH_ENDPOINT"] = endpoint.rstrip("/")
    resolve_destination()
    _clear_langsmith_cache()


def _clear_langsmith_cache() -> None:
    try:
        from langsmith import utils as langsmith_utils

        langsmith_utils.get_env_var.cache_clear()
    except (
        ImportError,
        AttributeError,
    ):  # older/newer client: env change is enough
        pass


def _agent_address() -> tuple[str, str] | None:
    agent = os.environ.get("LANGSMITH_AGENT_ID", "").strip()
    environment = os.environ.get("LANGSMITH_AGENT_ENVIRONMENT", "").strip()
    return (agent, environment) if agent and environment else None


def resolve_destination() -> str:
    """Make sure the LangSmith client has exactly one destination.

    With LANGSMITH_AGENT_ID and LANGSMITH_AGENT_ENVIRONMENT set, the client
    addresses runs to that agent environment, and LangSmith files them in its
    project ("resume-production" for resume / production). If LANGSMITH_PROJECT
    is set as well, the client refuses to choose and traces nothing
    (EnvAddressError: "neither outranks the other"). That is what kept the live
    site untraced, so the agent address wins and LANGSMITH_PROJECT is removed,
    with one warning. Without an address, LANGSMITH_PROJECT is used as before.

    Returns "address", "project" or "default".
    """
    if _agent_address() is not None:
        if os.environ.pop("LANGSMITH_PROJECT", "").strip():
            logger.warning(
                "LANGSMITH_PROJECT is ignored: LANGSMITH_AGENT_ID and "
                "LANGSMITH_AGENT_ENVIRONMENT already choose where traces "
                "go. Remove it."
            )
        os.environ.pop("LANGCHAIN_PROJECT", None)
        return "address"
    return (
        "project"
        if os.environ.get("LANGSMITH_PROJECT", "").strip()
        else "default"
    )


def tracing_status() -> str:
    """For /api/health: "on", "off" (configured, but the startup check failed),
    "checking" (startup check not finished) or "not configured". Never the key.
    """
    if not tracing_enabled():
        with _lock:
            return "off" if _available is False else "not configured"
    with _lock:
        return (
            "checking"
            if _available is None
            else ("on" if _available else "off")
        )


def tracing_project() -> str:
    """Where traces land: the agent environment's project
    ("<agent>-<environment>", e.g. resume-production) when the agent address is
    set, else LANGSMITH_PROJECT."""
    if address := _agent_address():
        return f"{address[0]}-{address[1]}"
    return os.environ.get("LANGSMITH_PROJECT", "").strip() or "default"


class _UploadErrors(logging.Handler):
    """Counts the LangSmith client's own upload failures (it logs them at ERROR
    and never raises), keeping only a short reason such as "HTTP 403"."""

    REASON = re.compile(r"\b(4\d\d|5\d\d)\b")

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.count = 0
        self.last = ""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = record.getMessage()
        # A bad log record must never break tracing.
        except Exception:  # noqa: BLE001
            text = ""
        match = self.REASON.search(text)
        if match:
            reason = f"HTTP {match.group(1)}"
        elif "connect" in text.lower() or "timeout" in text.lower():
            reason = "connection error"
        else:
            reason = "upload error"
        with _lock:
            self.count += 1
            self.last = reason


UPLOAD_ERRORS = _UploadErrors()


def tracing_details() -> dict[str, object]:
    """What the LangSmith client itself will do, for /api/health (never the
    key): whether it traces, the project it sends to, and upload failures so
    far."""
    details: dict[str, object] = {}
    try:
        from langsmith import utils as langsmith_utils

        details["tracing_client"] = (
            "on" if langsmith_utils.tracing_is_enabled() else "off"
        )
        if address := _agent_address():
            details["tracing_destination"] = (
                f"agent {address[0]} / {address[1]}"
            )
        else:
            details["tracing_destination"] = (
                f"project {langsmith_utils.get_tracer_project()}"
            )
    # Health must answer even if the client changes.
    except Exception:  # noqa: BLE001
        details["tracing_client"] = "unknown"
    with _lock:
        details["tracing_upload_errors"] = UPLOAD_ERRORS.count
        if UPLOAD_ERRORS.last:
            details["tracing_last_error"] = UPLOAD_ERRORS.last
    return details


def tracing_enabled() -> bool:
    return os.environ.get(
        "LANGSMITH_TRACING", ""
    ).strip().lower() == "true" and bool(
        os.environ.get("LANGSMITH_API_KEY", "").strip()
    )


def tracing_active() -> bool:
    """Configured, and not found broken by the startup check."""
    with _lock:
        return tracing_enabled() and _available is not False


def api_base() -> str:
    """LANGSMITH_ENDPOINT as a bare host, ready for /api/v2/... paths.

    The SDK accepts the endpoint with or without a trailing /api or /api/v1,
    so both are trimmed here the same way it does.
    """
    endpoint = (
        os.environ.get("LANGSMITH_ENDPOINT", "").strip() or DEFAULT_ENDPOINT
    ).rstrip("/")
    for suffix in ("/api/v1", "/api"):
        if endpoint.endswith(suffix):
            return endpoint[: -len(suffix)]
    return endpoint


def check_tracing_connection(timeout: float = 5.0) -> bool:
    """Is LangSmith reachable with this key? Turns tracing off if not."""
    global _available
    if not tracing_enabled():
        return False
    try:
        # v2: LangSmith retires the v1 project endpoints (brownouts answer
        # 410).
        response = requests.get(
            f"{api_base()}/api/v2/sessions",
            params={"page_size": 1},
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
            "LangSmith tracing is off for this run (%s%s); chat is "
            "unaffected.",
            reason,
            ": check LANGSMITH_API_KEY"
            if reason in {"HTTP 401", "HTTP 403"}
            else "",
        )
    return ok


def disable_tracing() -> None:
    """Switch tracing off process-wide (LangSmith caches its env lookups)."""
    os.environ["LANGSMITH_TRACING"] = "false"
    _clear_langsmith_cache()


def start_tracing_check() -> None:
    if not tracing_enabled():
        if os.environ.get("LANGSMITH_TRACING", "").strip().lower() == "true":
            logger.warning(
                "LANGSMITH_TRACING is true but LANGSMITH_API_KEY is empty: "
                "no traces are sent."
            )
        return
    normalize_tracing_environment()
    # The uploader retries on its own; keep its per-batch warnings out of the
    # log, but count its failures (shown in /api/health).
    client_logger = logging.getLogger("langsmith.client")
    client_logger.setLevel(logging.ERROR)
    if UPLOAD_ERRORS not in client_logger.handlers:
        client_logger.addHandler(UPLOAD_ERRORS)
    threading.Thread(
        target=check_tracing_connection, name="langsmith-check", daemon=True
    ).start()


def reset_tracing_state() -> None:
    global _available
    with _lock:
        _available = None
    try:
        from langsmith import utils as langsmith_utils

        langsmith_utils.get_env_var.cache_clear()
    except (ImportError, AttributeError):
        pass
