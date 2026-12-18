"""The LangSmith card on the admin panel: tracing status and the latest traces.

LangSmith can't be embedded in another site, so the server reads its API with
the app's own LANGSMITH_API_KEY and the card links to each trace. Shown:

* whether tracing is on, where traces go (the agent address, e.g. Resume /
  production, i.e. the project resume-production) and upload failures, from
  :mod:`app.tracing` (the same data as /api/health);
* the newest root runs of that project: time, name, status, duration, tokens,
  and a link to the trace in LangSmith.

Only run metadata is read, never a run's inputs or outputs (the visitor's
question and the answer stay in LangSmith, behind its own sign-in). Results are
cached for :data:`CACHE_SECONDS`, so the admin panel's auto-refresh doesn't
call LangSmith every 20 seconds, and a LangSmith problem only shows as a
message on the card: it never breaks the admin panel.
"""

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import requests

from app.tracing import (
    api_base,
    tracing_details,
    tracing_project,
    tracing_status,
)

logger = logging.getLogger(__name__)

APP_URL = "https://smith.langchain.com"
CACHE_SECONDS = 30
RUNS_SHOWN = 100
RUNS_WINDOW_DAYS = 30  # v2 looks back 1 day unless told otherwise
TIMEOUT_SECONDS = 6
# v2 returns only the fields asked for; never INPUTS or OUTPUTS.
RUN_FIELDS = [
    "ID",
    "NAME",
    "STATUS",
    "START_TIME",
    "END_TIME",
    "TOTAL_TOKENS",
    "ERROR",
    "APP_PATH",
]


@dataclass
class Overview:
    status: str
    project: str
    details: dict[str, Any]
    project_url: str = ""
    runs: list[dict[str, Any]] = field(default_factory=list)
    problem: str = ""


_lock = threading.Lock()
_cache: tuple[float, Overview] | None = None


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _app_url(path: Any) -> str:
    """A LangSmith link, only for paths LangSmith itself returned (/o/...)."""
    return (
        f"{APP_URL}{path}"
        if isinstance(path, str) and path.startswith("/o/")
        else ""
    )


def _run(item: dict[str, Any]) -> dict[str, Any]:
    started = _parse_time(item.get("start_time"))
    ended = _parse_time(item.get("end_time"))
    seconds = (ended - started).total_seconds() if started and ended else None
    tokens = item.get("total_tokens")
    return {
        "started": started,
        "name": str(item.get("name") or "run")[:60],
        "status": str(item.get("status") or "unknown").lower()[:20],
        "seconds": round(seconds, 1) if seconds is not None else None,
        "tokens": int(tokens) if isinstance(tokens, int | float) else None,
        "error": bool(item.get("error")),
        "url": _app_url(item.get("app_path")),
    }


def _fetch(project: str) -> tuple[str, list[dict[str, Any]], str]:
    """(project link, newest root runs, problem) from the LangSmith v2 API."""
    key = os.environ.get("LANGSMITH_API_KEY", "").strip()
    endpoint = api_base()
    headers = {"x-api-key": key}
    try:
        response = requests.get(
            f"{endpoint}/api/v2/sessions",
            params={"name": project, "page_size": 1},
            headers=headers,
            timeout=TIMEOUT_SECONDS,
        )
        if response.status_code >= 400:
            return "", [], f"LangSmith answered HTTP {response.status_code}."
        sessions = response.json().get("items", [])
        if not sessions:
            return (
                "",
                [],
                (
                    f"No project named {project} yet: it appears with the "
                    "first trace."
                ),
            )
        session = sessions[0]
        project_url = ""
        if session.get("tenant_id") and session.get("id"):
            project_url = (
                f"{APP_URL}/o/{session['tenant_id']}/projects/p/"
                f"{session['id']}"
            )
        since = datetime.now(UTC) - timedelta(days=RUNS_WINDOW_DAYS)
        response = requests.post(
            f"{endpoint}/api/v2/runs/query",
            json={
                "project_ids": [session["id"]],
                "is_root": True,
                "page_size": RUNS_SHOWN,
                "min_start_time": since.isoformat(),
                "selects": RUN_FIELDS,
            },
            headers=headers,
            timeout=TIMEOUT_SECONDS,
        )
        if response.status_code >= 400:
            return (
                project_url,
                [],
                f"Couldn't list the runs (HTTP {response.status_code}).",
            )
        runs = [
            _run(item)
            for item in response.json().get("items", [])
            if isinstance(item, dict)
        ]
        return project_url, runs, ""
    except (
        requests.RequestException,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        logger.warning(
            "Could not read LangSmith for the admin panel (%s).",
            type(error).__name__,
        )
        return "", [], "LangSmith couldn't be reached just now."


def tracing_overview(force: bool = False) -> Overview:
    """Status plus the newest traces, cached for a short while."""
    global _cache
    now = time.monotonic()
    with _lock:
        if not force and _cache and now - _cache[0] < CACHE_SECONDS:
            return _cache[1]
    status = tracing_status()
    project = tracing_project()
    details = tracing_details() if status != "not configured" else {}
    overview = Overview(status=status, project=project, details=details)
    if status == "not configured":
        overview.problem = (
            "Tracing isn't configured (no LANGSMITH_API_KEY, or "
            "LANGSMITH_TRACING isn't true)."
        )
    elif status == "off":
        overview.problem = (
            "Tracing is off: LangSmith rejected the key or couldn't be "
            "reached at startup."
        )
    else:
        overview.project_url, overview.runs, overview.problem = _fetch(project)
    with _lock:
        _cache = (now, overview)
    return overview


def clear_cache() -> None:
    global _cache
    with _lock:
        _cache = None
