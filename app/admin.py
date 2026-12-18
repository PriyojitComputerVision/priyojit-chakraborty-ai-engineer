"""Password-protected admin panel.

* ``GET  /admin``         the dashboard once signed in; otherwise "Not allowed"
  (403, app.stop_page): there is no sign-in form here
* ``POST /admin/login``   username + password (PBKDF2-hashed in .env), from the
  home page's sign-in popup only (JSON); a plain form post gets "Not allowed"
* ``POST /admin/logout``
* ``POST /admin/resume``  upload a new resume PDF: validated, swapped in
  atomically, and re-indexed in the background. While that runs, the public
  site shows the "new resume coming soon" page.
* ``POST /admin/db-refresh`` prune old log rows and compact now (confirm first)
* ``POST /admin/ip-data-refresh`` reload the IP location data now, in the
  background
* ``GET  /admin/status``  JSON status for the update job

Every admin action is checked with admin-level RBAC/ABAC
(``app.access_control.ADMIN_POLICIES``). Forms carry a per-session CSRF token.
"""

import hashlib
import hmac
import io
import logging
import os
import re
import secrets
import shutil
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Annotated, Any

import psycopg
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from pydantic import ValidationError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.access_control import (
    LLM_USAGE_RESOURCE,
    Principal,
    Resource,
    is_authorized,
)
from app.admin_markdown import markdown_html
from app.assets import asset_url
from app.certificates import (
    CertificateIn,
    add_certificate,
    approve_certificate,
    list_certificates,
    reject_certificate,
    sync_extracted_certificates,
)
from app.chat_log import list_chat_conversations
from app.contact import list_contact_messages
from app.db_refresh import (
    BY_ADMIN,
    database_size,
    gigabytes,
    last_refresh,
    last_refresh_error,
    refresh_running,
    start_admin_refresh,
)
from app.db_refresh import KEPT as KEPT_ON_REFRESH
from app.feedback import list_feedback
from app.geoip import ATTRIBUTION as GEOIP_ATTRIBUTION
from app.geoip import ATTRIBUTION_URL as GEOIP_ATTRIBUTION_URL
from app.geoip import import_running as ip_import_running
from app.geoip import import_status as import_ip_status
from app.geoip import last_import_error as last_ip_import_error
from app.geoip import start_admin_import as start_admin_ip_import
from app.langsmith_view import tracing_overview
from app.link_clicks import RESUME, TARGETS, link_counts
from app.reports_export import build_workbook as build_reports_workbook
from app.settings import Settings
from app.stop_page import not_allowed_page
from app.storage import storage_is_source_of_truth, upload_resume_pdf
from app.usage import IST, daily_usage, ist_today
from app.visitors import (
    VISITORS_SINCE_LABEL,
    visitor_counts,
    visitor_locations,
)

logger = logging.getLogger(__name__)
router = APIRouter()

PBKDF2_ITERATIONS = 390_000
MAX_LOGIN_FAILURES = 5
ADMIN_RESOURCE = Resource(name="admin_panel", classification="internal")

# MAX_LOGIN_FAILURES counts per browser session, and a script can drop the
# cookie to get a new session. These count failures in the process, per client
# address and across every client, over a sliding window. The overall cap still
# holds if the address is spoofed; its cost is that a flood also locks the
# owner out until the window passes.
LOGIN_WINDOW_SECONDS = 15 * 60
MAX_LOGIN_FAILURES_PER_CLIENT = 10
MAX_LOGIN_FAILURES_OVERALL = 30
_login_lock = threading.Lock()
_login_failures: dict[str, deque[float]] = {}
_login_failures_overall: deque[float] = deque()


def _prune(times: deque[float], now: float) -> None:
    while times and now - times[0] >= LOGIN_WINDOW_SECONDS:
        times.popleft()


def _login_throttled(client: str, now: float) -> bool:
    with _login_lock:
        _prune(_login_failures_overall, now)
        mine = _login_failures.get(client)
        if mine is not None:
            _prune(mine, now)
            if not mine:
                del _login_failures[client]
                mine = None
        return len(_login_failures_overall) >= MAX_LOGIN_FAILURES_OVERALL or (
            mine is not None and len(mine) >= MAX_LOGIN_FAILURES_PER_CLIENT
        )


def _record_login_failure(client: str, now: float) -> None:
    with _login_lock:
        _login_failures.setdefault(client, deque()).append(now)
        _login_failures_overall.append(now)


def reset_login_throttle() -> None:
    with _login_lock:
        _login_failures.clear()
        _login_failures_overall.clear()


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), iterations
    )
    return f"pbkdf2_sha256${iterations}${salt}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


# --- resume update job -------------------------------------------------------


@dataclass
class UpdateState:
    in_progress: bool = False
    started_at: float | None = None
    finished_at: float | None = None
    error: str | None = None
    chunks: int | None = None


_update_lock = threading.Lock()
UPDATE_STATE = UpdateState()


def resume_update_in_progress() -> bool:
    return UPDATE_STATE.in_progress


# Fixed, user-facing upload errors. The page shows these strings, never the
# text of an exception (which could expose internals).
UPLOAD_ERRORS: dict[str, str] = {
    "too_large": "The PDF is larger than the upload limit.",
    "not_pdf": "The file is not a PDF.",
    "encrypted": "Encrypted PDFs are not supported.",
    "unreadable": "The PDF could not be read.",
    "no_text": "The PDF has no extractable text; export it with selectable "
    "text.",
    "busy": "A resume update is already running.",
    "wrong_type": "Only PDF files can be uploaded (a .pdf file of type "
    "application/pdf).",
    "storage": (
        "The new resume couldn't be saved to storage, so it was not "
        "published; the previous resume is still live. Check the storage "
        "settings and try again."
    ),
}
UPDATE_FAILED_MESSAGE = (
    "Re-indexing failed, so the previous resume was restored; see the server "
    "logs."
)

# What a browser declares for a PDF. Declared types can be faked, so the
# content is checked too (it must start with the PDF signature, then pypdf must
# read it).
PDF_CONTENT_TYPES = frozenset({"application/pdf", "application/x-pdf"})


def check_upload_type(content_type: str | None, filename: str | None) -> None:
    """Reject anything not declared as a PDF (MIME type and .pdf name)."""
    declared = (content_type or "").split(";", 1)[0].strip().casefold()
    if declared not in PDF_CONTENT_TYPES or not (
        filename or ""
    ).casefold().endswith(".pdf"):
        raise ResumeUploadError("wrong_type")


class ResumeUploadError(ValueError):
    """A rejected upload; ``code`` is a key of ``UPLOAD_ERRORS``."""

    def __init__(self, code: str) -> None:
        super().__init__(UPLOAD_ERRORS[code])
        self.code = code


def validate_resume_pdf(data: bytes, max_bytes: int) -> int:
    """Return the page count of a valid, text-bearing PDF or raise
    ResumeUploadError.
    """
    if len(data) > max_bytes:
        raise ResumeUploadError("too_large")
    if not data.startswith(b"%PDF-"):
        raise ResumeUploadError("not_pdf")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ResumeUploadError("encrypted")
        pages = len(reader.pages)
        text = "".join((page.extract_text() or "") for page in reader.pages)
    except PdfReadError as error:
        raise ResumeUploadError("unreadable") from error
    if pages == 0 or len(text.strip()) < 200:
        raise ResumeUploadError("no_text")
    return pages


def _run_resume_update(settings: Settings, backup: Path | None) -> None:
    from app.index_sync import ensure_index_current

    try:
        ensure_index_current(settings, force=True)
        from app.index_sync import read_index_status

        UPDATE_STATE.chunks = read_index_status(settings).chunk_count
        UPDATE_STATE.error = None
        try:
            # New certificates in the uploaded PDF go to the review queue
            # (pending).
            sync_extracted_certificates(settings)
        except Exception:
            logger.exception(
                "Certificate extraction failed after resume upload."
            )
        if backup is not None:
            backup.unlink(missing_ok=True)
    except Exception:
        # Details go to the (redacted) server log only; the dashboard shows a
        # fixed text.
        logger.exception("Resume update failed; restoring the previous PDF.")
        UPDATE_STATE.error = UPDATE_FAILED_MESSAGE
        if backup is not None and backup.is_file():
            os.replace(backup, settings.resume_pdf_path)
            # Storage already has the new PDF: put the previous one back there
            # too, or the next restart would restore the version that failed.
            if storage_is_source_of_truth(settings):
                try:
                    upload_resume_pdf(settings)
                except Exception:
                    logger.exception(
                        "Could not restore the previous resume in storage."
                    )
    finally:
        UPDATE_STATE.in_progress = False
        UPDATE_STATE.finished_at = time.time()


def start_resume_update(settings: Settings, data: bytes) -> None:
    """Swap the PDF in atomically and re-index it in a background thread."""
    with _update_lock:
        if UPDATE_STATE.in_progress:
            raise ResumeUploadError("busy")
        target = settings.resume_pdf_path
        temporary = target.with_suffix(".uploading.pdf")
        backup = (
            target.with_suffix(".previous.pdf") if target.is_file() else None
        )
        temporary.write_bytes(data)
        if backup is not None:
            shutil.copy2(target, backup)
        os.replace(temporary, target)  # atomic on the same filesystem
        # Storage holds the resume across restarts (the image has none), so the
        # new PDF must get there before it counts as published. Done here, not
        # in the background, so the admin sees the failure on the spot.
        if storage_is_source_of_truth(settings):
            try:
                upload_resume_pdf(settings)
            except Exception as error:
                logger.exception(
                    "Resume upload to storage failed; keeping the previous "
                    "PDF."
                )
                if backup is not None and backup.is_file():
                    os.replace(backup, target)
                else:
                    target.unlink(missing_ok=True)
                raise ResumeUploadError("storage") from error
        UPDATE_STATE.in_progress = True
        UPDATE_STATE.started_at = time.time()
        UPDATE_STATE.finished_at = None
        UPDATE_STATE.error = None
    threading.Thread(
        target=_run_resume_update,
        args=(settings, backup),
        daemon=True,
        name="resume-update",
    ).start()


# --- authentication / authorization ------------------------------------------


def _admin_enabled(settings: Settings) -> bool:
    return bool(settings.admin_username and settings.admin_password_hash)


def admin_principal(request: Request) -> Principal | None:
    subject = request.session.get("admin_subject")
    if not subject:
        return None
    return Principal(
        subject=str(subject),
        roles=frozenset({"admin"}),
        attributes={
            "clearance": "internal",
            "purpose": "resume_maintenance",
            "authenticated": "true",
            "login_at": str(request.session.get("admin_login_at", 0)),
        },
    )


def _require_admin(request: Request, action: str) -> Principal:
    principal = admin_principal(request)
    if principal is None or not is_authorized(
        principal, action, ADMIN_RESOURCE
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin sign-in required.",
        )
    return principal


def _csrf_token(request: Request) -> str:
    return request.session.setdefault("admin_csrf", secrets.token_urlsafe(24))


def _check_csrf(request: Request, token: str) -> None:
    expected = request.session.get("admin_csrf")
    if not expected or not hmac.compare_digest(str(expected), token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Invalid form token."
        )


def _settings() -> Settings:
    return Settings()


SettingsDep = Annotated[Settings, Depends(_settings)]


# --- pages
# ---------------------------------------------------------------------


# Back returns to the previous page on this site (admin.js); without
# JavaScript, or when the visitor arrived from elsewhere, both links go to the
# homepage.
ADMIN_NAV = (
    "<nav class='admin-nav' aria-label='Admin navigation'>"
    "<a href='/' class='nav-back' data-back>← Back</a>"
    "<a href='/' class='nav-home'>Home</a>"
    "</nav>"
)


def _page(title: str, body: str, script: bool = False) -> HTMLResponse:
    # admin.js runs on every admin page (Back link); `script` is kept for
    # callers.
    del script
    return HTMLResponse(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<meta name='robots' content='noindex'>"
        f"<title>{escape(title)}</title>"
        f"<link rel='stylesheet' href='{asset_url('admin.css')}'>"
        # text-prefs.js sets the light/dark view before the page draws.
        f"<script src='{asset_url('text-prefs.js')}'></script><script "
        f"src='{asset_url('admin.js')}' defer></script><script "
        f"src='{asset_url('admin-agent.js')}' defer></script></head><body>"
        f"<main class='admin'>{ADMIN_NAV}{body}</main></body></html>"
    )


# The Admin agent (the manager), answers to the admin alone: he appears only on
# the admin pages. Sign-in happens in the home page's popup (static/app.js),
# where he asks for the username and password and Bruno the bouncer turns away
# wrong ones. admin-agent.js draws him and acts out every admin action; the
# words are in the HTML, so they read fine without JavaScript.
AGENT_NAMES = {
    "manager": "Admin agent · Manager",
    "bouncer": "Bruno · Security",
}


def _office(
    scene: str, lines: list[tuple[str, str]], welcome: bool = False
) -> str:
    figures = "".join(
        f"<span class='office-figure office-{kind}' "
        f"data-figure='{kind}'></span>"
        for kind in dict.fromkeys(kind for kind, _ in lines)
    )
    bubbles = "".join(
        "<p class='office-line "
        f"office-line-{kind}'><strong>{escape(AGENT_NAMES[kind])}</strong>"
        f"<span class='office-text'>{escape(text)}</span></p>"
        for kind, text in lines
    )
    return (
        f"<aside class='office office-{scene}' id='office' "
        f"data-scene='{scene}'{' data-welcome' if welcome else ''} "
        "aria-live='polite' aria-label='Admin agents'><div "
        f"class='office-stage'>{figures}<span class='office-props' "
        "aria-hidden='true'></span></div><div "
        f"class='office-bubbles'>{bubbles}</div></aside>"
    )


def _format_time(value: float | None) -> str:
    return (
        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))
        if value
        else "-"
    )


def _ist(value: datetime) -> str:
    return value.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def chat_payload(settings: Settings) -> dict[str, Any]:
    """Chat history as plain JSON data: used for the first render and live
    updates.
    """
    limit = settings.chat_log_max_conversations
    if limit <= 0:
        return {"limit": 0, "status": "off", "conversations": []}
    try:
        conversations = list_chat_conversations(settings.database_url, limit)
    except psycopg.Error:
        return {"limit": limit, "status": "error", "conversations": []}
    return {
        "limit": limit,
        "status": "ok",
        "conversations": [
            {
                "session": conversation["session"],
                "last_at": conversation["last_at"].isoformat(),
                "last_label": _ist(conversation["last_at"]),
                "turns": [
                    {
                        "question": turn["question"],
                        "answer": turn["answer"],
                        "outcome": turn["outcome"],
                        "label": _ist(turn["created_at"]),
                        "pages": turn["pages"],
                    }
                    for turn in conversation["turns"]
                ],
            }
            for conversation in conversations
        ],
    }


def _chat_log_html(payload: dict[str, Any]) -> str:
    if payload["status"] == "off":
        return (
            "<p class='hint'>Chat history is turned off "
            "(CHAT_LOG_MAX_CONVERSATIONS=0).</p>"
        )
    if payload["status"] == "error":
        return "<p class='error'>Chats are unavailable (database error).</p>"
    if not payload["conversations"]:
        return "<p>No chats yet.</p>"
    blocks = []
    for conversation in payload["conversations"]:
        turns = conversation["turns"]
        items = "".join(
            f"<div class='chat-turn'><p class='q'>{escape(turn['question'])}"
            f"</p><div class='a md'>{markdown_html(turn['answer'])}</div>"
            f"<div class='chat-meta'><span>{escape(turn['label'])}</span>"
            f"<span class='badge {escape(turn['outcome'].split(':')[0])}'>"
            f"{escape(turn['outcome'].replace('_', ' '))}</span>"
            + (
                "<span>pages "
                f"{escape(', '.join(str(page) for page in turn['pages']))}"
                "</span>"
                if turn["pages"]
                else ""
            )
            + "</div></div>"
            for turn in turns
        )
        blocks.append(
            f"<details data-session='{escape(conversation['session'])}'>"
            f"<summary><strong>{escape(conversation['last_label'])}</strong>"
            f"<span class='first-q'>{escape(turns[0]['question'])}</span>"
            f"<span class='badge'>{len(turns)} question"
            f"{'s' if len(turns) != 1 else ''}</span><span "
            f"class='hint'>session {escape(conversation['session'])}</span>"
            f"</summary>{items}</details>"
        )
    return "".join(blocks)


def _chats_section(settings: Settings) -> str:
    payload = chat_payload(settings)
    return (
        "<section class='card' id='chats'><h2>Visitor chats <span "
        f"class='hint'>· latest {payload['limit']} conversations</span> "
        "<span class='live' id='chat-live' title='Refreshes on its own' "
        "hidden><span class='refresh-icon' aria-hidden='true'>⟳</span> "
        "auto-refresh</span></h2><p class='hint'>Updates on its own every "
        "few seconds. Questions are stored after the input guardrails "
        "(emails, phone numbers and other personal data are already "
        "redacted; blocked prompts are not stored). Sessions are shown as a "
        "one-way hash. Older conversations are deleted "
        "automatically.</p><div class='chat-log scroll-box' id='chat-log' "
        "data-src='/admin/chats' tabindex='0' aria-label='Visitor "
        f"chats'>{_chat_log_html(payload)}</div></section>"
    )


FEEDBACK_SHOWN = 100


def feedback_payload(settings: Settings) -> dict[str, Any]:
    """Thumbs up/down votes as plain JSON data: used for the first render and
    live updates.
    """
    limit = min(FEEDBACK_SHOWN, settings.feedback_max_rows)
    if settings.feedback_max_rows <= 0:
        return {"status": "off", "limit": 0, "up": 0, "down": 0, "items": []}
    try:
        data = list_feedback(settings.database_url, limit)
    except psycopg.Error:
        return {
            "status": "error",
            "limit": limit,
            "up": 0,
            "down": 0,
            "items": [],
        }
    return {
        "status": "ok",
        "limit": limit,
        "kept": settings.feedback_max_rows,
        "up": data["up"],
        "down": data["down"],
        "items": [
            {
                "label": _ist(item["created_at"]),
                "session": item["session"],
                "rating": item["rating"],
                "comment": item["comment"],
                "question_raw": item["question_raw"],
                "question": item["question"],
                "answer": item["answer"],
                "outcome": item["outcome"],
                "blocked": item["blocked"],
                "block_reasons": item["block_reasons"],
            }
            for item in data["items"]
        ],
    }


def _feedback_item_html(item: dict[str, Any]) -> str:
    down = item["rating"] == "down"
    blocked = (
        "<span class='badge blocked'>blocked by guardrails"
        + (
            f": {escape(', '.join(item['block_reasons']))}"
            if item["block_reasons"]
            else ""
        )
        + "</span>"
        if item["blocked"]
        else ""
    )
    return (
        f"<article class='fb-item {'down' if down else 'up'}'><div "
        "class='chat-meta'><span class='badge vote "
        f"{'down' if down else 'up'}'>"
        f"{'👎 Thumbs down' if down else '👍 Thumbs up'}</span><span>"
        f"{escape(item['label'])}</span>{blocked}<span class='badge "
        f"{escape(item['outcome'].split(':')[0])}'>"
        f"{escape(item['outcome'].replace('_', ' '))}</span><span "
        f"class='hint'>session {escape(item['session'])}</span></div>"
        + (
            f"<p class='why'>{escape(item['comment'])}</p>"
            if item["comment"]
            else ""
        )
        + f"<p class='q'>{escape(item['question_raw'])}</p>"
        + (
            f"<p class='q-redacted'>{escape(item['question'])}</p>"
            if item["question"] != item["question_raw"]
            else ""
        )
        + f"<div class='a md'>{markdown_html(item['answer'])}</div></article>"
    )


def _feedback_log_html(payload: dict[str, Any]) -> str:
    if payload["status"] == "off":
        return (
            "<p class='hint'>Feedback storage is turned off "
            "(FEEDBACK_MAX_ROWS=0).</p>"
        )
    if payload["status"] == "error":
        return "<p class='error'>Feedback is unavailable (database error).</p>"
    if not payload["items"]:
        return "<p>No ratings yet.</p>"
    return "".join(_feedback_item_html(item) for item in payload["items"])


def _feedback_section(settings: Settings) -> str:
    payload = feedback_payload(settings)
    return (
        "<section class='card' id='feedback' data-refresh><h2>Answer "
        f"feedback <span class='hint'>· newest {payload['limit']} "
        "ratings</span></h2><p class='fb-totals' id='feedback-totals'><span "
        f"class='badge vote up'>👍 {payload['up']:,}</span> <span "
        f"class='badge vote down'>👎 {payload['down']:,}</span></p><p "
        "class='hint'>Thumbs up and down from visitors, collected by Felix "
        "and Fern, the feedback agents. A thumbs down always comes with the "
        "visitor's reason. The question is kept exactly as typed, before "
        "redaction and before any block (with the redacted version under it "
        "when they differ), so you can see whether a block was right; the "
        "comment is kept as written. Ratings are kept apart from the chat "
        "history and are not deleted with older chats.</p><div "
        "class='feedback-log scroll-box' id='feedback-log' tabindex='0' "
        f"aria-label='Answer feedback'>{_feedback_log_html(payload)}</div>"
        "</section>"
    )


# Traffic light for today's calls: share of the daily limit used.
CALLS_YELLOW_AT = 0.5
CALLS_RED_AT = 0.8
CALL_LEVEL_TEXT = {
    "green": "Plenty left",
    "yellow": "Over half used",
    "red": "Nearly used up",
    "stopped": "Limit reached: chatbot paused",
}


def call_level(used: int, limit: int, available: bool = True) -> str:
    """green under 50% of the day's limit, yellow from 50%, red from 80%."""
    if not available or limit <= 0 or used >= limit:
        return "stopped"
    share = used / limit
    if share >= CALLS_RED_AT:
        return "red"
    if share >= CALLS_YELLOW_AT:
        return "yellow"
    return "green"


def _locations_payload(settings: Settings) -> dict[str, Any]:
    """Top visitor places (VISITOR_TOP_LOCATIONS; city, state, country), with
    today's (IST) count.
    """
    today = ist_today()
    base: dict[str, Any] = {
        "date": f"{today.day} {today:%b %Y}",
        "source": GEOIP_ATTRIBUTION,
        "limit": settings.visitor_top_locations,
    }
    try:
        found = visitor_locations(
            settings.database_url, today, settings.visitor_top_locations
        )
    except psycopg.Error:
        return {
            **base,
            "status": "error",
            "top": [],
            "unknown_total": None,
            "unknown_today": None,
            "opted_out_total": None,
            "opted_out_today": None,
        }
    return {
        **base,
        "status": "ok",
        "top": [
            {
                "label": place.label,
                "country_code": place.country_code,
                "total": place.total,
                "today": place.today,
            }
            for place in found.top
        ],
        "unknown_total": found.unknown_total,
        "unknown_today": found.unknown_today,
        "opted_out_total": found.opted_out_total,
        "opted_out_today": found.opted_out_today,
    }


def stats_payload(settings: Settings, principal: Principal) -> dict[str, Any]:
    """Today's OpenRouter calls and the visitor counts, for the dashboard card.

    The call count is included only for principals granted admin:view_llm_usage
    (RBAC: admin role; ABAC: maintenance purpose, internal clearance, fresh
    login).
    """
    calls: dict[str, Any] | None = None
    if is_authorized(principal, "admin:view_llm_usage", LLM_USAGE_RESOURCE):
        usage = daily_usage(settings)
        level = call_level(usage.used, usage.limit, usage.available)
        calls = {
            "used": usage.used,
            "limit": usage.limit,
            "remaining": usage.remaining,
            "level": level,
            "level_text": CALL_LEVEL_TEXT[level],
            "resets_at_label": usage.resets_at_label,
        }
    try:
        counts = visitor_counts(settings.database_url, ist_today(), fresh=True)
        visitors: dict[str, Any] = {
            "status": "ok",
            "total": counts.total,
            "today": counts.today,
        }
    except psycopg.Error:
        visitors = {"status": "error", "total": None, "today": None}
    locations = _locations_payload(settings)
    try:
        links = link_counts(settings.database_url, ist_today())
        pdf = links[RESUME]
        downloads: dict[str, Any] = {
            "status": "ok",
            "total": pdf.total,
            "today": pdf.today,
            "website": pdf.website,
            "chatbot": pdf.chatbot,
            "sources": [
                {"source": source, "count": count}
                for source, count in pdf.sources
            ],
        }
        profile = [
            {
                "target": target,
                "label": label,
                "total": links[target].total,
                "today": links[target].today,
                "website": links[target].website,
                "chatbot": links[target].chatbot,
            }
            for target, label in TARGETS.items()
        ]
        clicks: dict[str, Any] = {
            "status": "ok",
            "total": sum(item["total"] for item in profile),
            "today": sum(item["today"] for item in profile),
            "website": sum(item["website"] for item in profile),
            "chatbot": sum(item["chatbot"] for item in profile),
            "links": profile,
        }
    except psycopg.Error:
        downloads = {
            "status": "error",
            "total": None,
            "today": None,
            "sources": [],
        }
        clicks = {"status": "error", "total": None, "today": None, "links": []}
    return {
        "calls": calls,
        "visitors": {**visitors, "since": VISITORS_SINCE_LABEL},
        "locations": locations,
        "downloads": downloads,
        "clicks": clicks,
    }


def _downloads_html(downloads: dict[str, Any]) -> str:
    if downloads["status"] != "ok":
        return (
            "<span class='error' data-stat='downloads-total'>Download count "
            "unavailable (database error).</span>"
        )
    rows = "".join(
        f"<li><span>{escape(item['source'])}</span><b>{item['count']:,}</b>"
        "</li>"
        for item in downloads["sources"]
    )
    return (
        "<span class='stat-value' data-stat='downloads-total'>"
        f"{downloads['total']:,}</span><span class='stat-label'>resume PDF "
        "downloads</span><span class='hint' data-stat='downloads-today'>"
        f"{downloads['today']:,} today</span><span class='split' "
        f"data-stat='downloads-split'>Website {downloads['website']:,} · "
        f"Chatbot {downloads['chatbot']:,}</span><ul class='sources' "
        "data-stat='downloads-sources' aria-label='Where downloads came "
        f"from'>{rows}</ul>"
    )


def _location_rows_html(locations: dict[str, Any]) -> str:
    rows = "".join(
        f"<tr><td>{rank}</td><td>{escape(place['label'])}</td>"
        f"<td>{place['today']:,}</td><td>{place['total']:,}</td></tr>"
        for rank, place in enumerate(locations["top"], start=1)
    )
    return rows or "<tr><td colspan='4'>No locations recorded yet.</td></tr>"


def _unplaced_text(locations: dict[str, Any]) -> str:
    return (
        "Opted out (Global Privacy Control or Do Not Track): "
        f"{locations['opted_out_today']:,} "
        f"today · {locations['opted_out_total']:,} all time. Unknown place: "
        f"{locations['unknown_today']:,} today · "
        f"{locations['unknown_total']:,} all time "
        "(visits before locations were recorded, or not found)."
    )


def _locations_html(locations: dict[str, Any]) -> str:
    """Top visitor places with today's and all-time counts."""
    if locations["status"] != "ok":
        body = (
            "<span class='error' data-stat='locations-rows'>Visitor "
            "locations unavailable (database error).</span>"
        )
    else:
        body = (
            "<div class='table-scroll'><table class='locations'><thead><tr>"
            "<th scope='col'>#</th><th scope='col'>Place</th><th "
            "scope='col' data-stat='locations-today-head'>Today "
            f"({escape(locations['date'])})</th><th scope='col'>All "
            "time</th></tr></thead><tbody data-stat='locations-rows'>"
            f"{_location_rows_html(locations)}</tbody></table></div><span "
            "class='hint' data-stat='locations-unknown'>"
            f"{escape(_unplaced_text(locations))}</span>"
        )
    return (
        "<div class='stat stat-wide' id='stat-locations'><span "
        "class='stat-head'><span class='tally-mark' "
        "aria-hidden='true'>📍</span><span class='stat-label'>Top "
        f"{int(locations.get('limit', 10))} visitor "
        f"locations</span></span>{body}<span class='hint'>City, state and "
        "country from the visitor's IP address, looked up offline; the "
        "address itself is never stored. The city is often the internet "
        f"provider's nearest hub. <a href='{GEOIP_ATTRIBUTION_URL}' "
        "target='_blank' rel='noopener noreferrer'>"
        f"{escape(GEOIP_ATTRIBUTION)}</a></span></div>"
    )


def _clicks_html(clicks: dict[str, Any]) -> str:
    if clicks["status"] != "ok":
        return (
            "<span class='error' data-stat='clicks-total'>Link clicks "
            "unavailable (database error).</span>"
        )
    rows = "".join(
        f"<li><span>{escape(item['label'])}</span>"
        f"<b>Website {item['website']:,} · Chatbot "
        f"{item['chatbot']:,}</b></li>"
        for item in clicks["links"]
    )
    return (
        "<span class='stat-value' data-stat='clicks-total'>"
        f"{clicks['total']:,}</span><span class='stat-label'>clicks on "
        "profile and project links</span><span class='hint' "
        f"data-stat='clicks-today'>{clicks['today']:,} today · once per "
        "browser, link and day</span><span class='split' "
        f"data-stat='clicks-split'>Website {clicks['website']:,} · Chatbot "
        f"{clicks['chatbot']:,}</span><ul class='sources' "
        f"data-stat='clicks-links' aria-label='Clicks per link'>{rows}</ul>"
    )


def _stats_html(payload: dict[str, Any]) -> str:
    calls = payload["calls"]
    visitors = payload["visitors"]
    if visitors["status"] == "ok":
        visitor_html = (
            "<span class='stat-value' data-stat='visitors-total'>"
            f"{visitors['total']:,}</span><span class='stat-label'>visitors "
            "in total</span><span class='hint' data-stat='visitors-today'>"
            f"{visitors['today']:,} today · counting since "
            f"{escape(visitors['since'])}</span>"
        )
    else:
        visitor_html = (
            "<span class='error' data-stat='visitors-total'>Visitor count "
            "unavailable (database error).</span>"
        )
    calls_html = ""
    if calls is not None:
        light_class = "red" if calls["level"] == "stopped" else calls["level"]
        calls_html = (
            "<div class='stat' id='stat-calls'><span "
            f"class='stat-head'><span class='light {light_class}' "
            "data-stat='light' role='img' aria-label='"
            f"{escape(calls['level_text'])}'></span><span class='stat-value' "
            f"data-stat='calls'>{calls['used']:,} / "
            f"{calls['limit']:,}</span></span><span class='stat-label'>LLM "
            "calls made today</span><span class='hint' "
            f"data-stat='calls-note'>{escape(calls['level_text'])} · "
            f"{calls['remaining']:,} left · resets "
            f"{escape(calls['resets_at_label'])}</span></div>"
        )
    return (
        calls_html
        + f"<div class='stat' id='stat-visitors'><span class='stat-head'>"
        "<span class='tally-mark' aria-hidden='true'>👥</span></span>"
        f"{visitor_html}</div><div class='stat' id='stat-downloads'><span "
        "class='stat-head'><span class='tally-mark' "
        "aria-hidden='true'>📄</span></span>"
        f"{_downloads_html(payload['downloads'])}</div><div class='stat' "
        "id='stat-clicks'><span class='stat-head'><span class='tally-mark' "
        f"aria-hidden='true'>🔗</span></span>{_clicks_html(payload['clicks'])}"
        f"</div>{_locations_html(payload['locations'])}"
    )


def _db_refresh_note(settings: Settings) -> str:
    """Database size against the refresh limit, and the latest refresh."""
    limit = gigabytes(settings.db_refresh_at_bytes)
    try:
        size = database_size(settings.database_url)
        latest = last_refresh(settings.database_url)
    except psycopg.Error:
        return (
            "<p class='hint' id='db-refresh'>Database size unavailable "
            "(database error).</p>"
        )
    note = (
        f"Database size: {escape(gigabytes(size))}; old log rows are "
        "cleared automatically "
        f"at {escape(limit)} (Neon's free plan stops at 0.5 GB)."
    )
    if refresh_running():
        note += " <strong>🧹 Refreshing the database now…</strong>"
    elif last_refresh_error():
        note += f" <strong>{escape(last_refresh_error() or '')}</strong>"
    if latest is not None:
        when = latest.refreshed_at.astimezone(IST)
        how = (
            "by the admin"
            if latest.triggered_by == BY_ADMIN
            else "automatically"
        )
        note += (
            f" <strong>🧹 Database refreshed {how} on {when.day} "
            f"{when:%b %Y, %I:%M %p} IST</strong>: it had reached "
            f"{escape(gigabytes(latest.size_before))} and is now "
            f"{escape(gigabytes(latest.size_after))}. Removed "
            f"{latest.rows_deleted:,} rows older than {latest.kept_days} "
            f"days ({escape(latest.detail)}). {escape(KEPT_ON_REFRESH)}"
        )
    return f"<p class='hint' id='db-refresh'>{note}</p>"


def _ip_data_note(settings: Settings) -> str:
    """Which month of IP location data is loaded, and whether an import is
    running.
    """
    try:
        loaded = import_ip_status(settings.database_url)
    except psycopg.Error:
        loaded = None
    if loaded is None:
        note = "IP location data: not loaded yet."
    else:
        month, imported_at, ranges, places = loaded
        when = imported_at.astimezone(IST)
        note = (
            f"IP location data: {escape(month)} ({ranges:,} ranges, "
            f"{places:,} places), imported {when.day} {when:%b %Y, %I:%M %p} "
            "IST; checked daily and reloaded when over "
            f"{settings.geoip_refresh_after_days} days old."
        )
    if ip_import_running():
        note += " <strong>⟳ Importing now (a few minutes)…</strong>"
    elif last_ip_import_error():
        note += f" <strong>{escape(last_ip_import_error() or '')}</strong>"
    return f"<p class='hint' id='ip-data'>{note}</p>"


def _maintenance_section(
    settings: Settings, principal: Principal, csrf: str
) -> str:
    """Database size and IP data status, each with its button when its own
    admin grant (RBAC + ABAC) allows it; refreshes live (data-refresh)."""
    buttons = ""
    if is_authorized(principal, "admin:refresh_database", ADMIN_RESOURCE):
        busy = " disabled" if refresh_running() else ""
        buttons += (
            "<form method='post' action='/admin/db-refresh' data-confirm="
            f"'Delete log rows older than {settings.db_refresh_keep_days} "
            "days and compact the database now?'>"
            f"<input type='hidden' name='csrf' value='{csrf}'>"
            f"<button type='submit' class='quiet'{busy}>🧹 Refresh database "
            "now</button></form>"
        )
    if is_authorized(principal, "admin:refresh_ip_data", ADMIN_RESOURCE):
        busy = " disabled" if ip_import_running() else ""
        buttons += (
            "<form method='post' action='/admin/ip-data-refresh' "
            "data-confirm='Download and reload the IP location data now? It "
            "takes a few minutes.'><input type='hidden' name='csrf' "
            f"value='{csrf}'><button type='submit' class='quiet'{busy}>⟳ "
            "Reload IP location data</button></form>"
        )
    actions = (
        f"<div class='maintenance-actions'>{buttons}</div>" if buttons else ""
    )
    return (
        "<div id='maintenance' data-refresh>"
        f"{_db_refresh_note(settings)}{_ip_data_note(settings)}{actions}</div>"
    )


def _can_export_reports(principal: Principal) -> bool:
    return all(
        is_authorized(principal, action, ADMIN_RESOURCE)
        for action in REPORT_GRANTS
    )


def _stats_section(
    settings: Settings, principal: Principal, csrf: str = ""
) -> str:
    payload = stats_payload(settings, principal)
    export = (
        "<p><a class='button' href='/admin/reports.xlsx' download>"
        "<span aria-hidden='true'>⬇</span> Download all reports "
        "(Excel)</a></p>"
        if _can_export_reports(principal)
        else ""
    )
    return (
        "<section class='card' id='stats'><h2>Today at a glance <span "
        "class='live' id='stats-live' title='Refreshes on its own' "
        "hidden><span class='refresh-icon' aria-hidden='true'>⟳</span> "
        f"auto-refresh</span></h2>{export}"
        f"{_maintenance_section(settings, principal, csrf)}<div "
        "class='stats' id='stats-body' data-src='/admin/stats'>"
        f"{_stats_html(payload)}</div><p class='hint legend'><span "
        "class='light green'></span> under 50% of the day's limit <span "
        "class='light yellow'></span> 50–80% <span class='light "
        "red'></span> over 80% or paused. Calls are every OpenRouter "
        "request (answers, embeddings, retries), counted per OpenRouter day "
        "(from 5:30 AM IST). Visitors are counted by Tilly, the visitor "
        "counter: one per browser, bots excluded. Resume PDF downloads "
        "count every link to the PDF, from any URL: the site's own buttons "
        "are named, other sites by their address (e.g. linkedin.com), and "
        "links with no referring page as direct. Link clicks count the "
        "LinkedIn, GitHub, email and phone links, and pentest-agent's PyPI "
        "and pepy.tech (downloads badge) links, once per browser, link and "
        "day.</p></section>"
    )


AGENT_WELCOME = (
    "Welcome back, sir! Your Admin agent, at your service. Everything on "
    "this desk answers to you alone. Let me pull up today's notes."
)
AGENT_BACK = (
    "Admin agent at the desk. Click any section and I'll pull out my notes "
    "on it."
)


def _resume_section(settings: Settings, csrf: str) -> str:
    from app.index_sync import read_index_status

    try:
        index = read_index_status(settings)
        # Not about age: "current" means the search index was built from
        # exactly this PDF (same SHA-256 and chunking). Startup keeps existing
        # chunks; only an upload (or an empty index) rebuilds it.
        if index.is_current:
            index_line = (
                f"In sync: {index.chunk_count} chunks, built from the "
                "current resume PDF."
            )
        elif UPDATE_STATE.in_progress:
            index_line = (
                "Refreshing: re-indexing the current resume PDF "
                f"({index.chunk_count} chunks so far)…"
            )
        else:
            index_line = (
                f"Using {index.chunk_count} chunks from an earlier copy of "
                "the PDF or chunk size. Upload the resume below to rebuild "
                "it (if the rebuild fails, the free embedding quota ran "
                "out: upload it again after 5:30 AM IST)."
            )
    except (psycopg.Error, OSError) as error:
        index_line = f"Unavailable ({type(error).__name__})."

    state = UPDATE_STATE
    if state.in_progress:
        update_line = f"Re-indexing since {_format_time(state.started_at)}…"
    elif state.error:
        update_line = (
            f"Last update failed: {escape(state.error)} (previous PDF "
            "restored)."
        )
    elif state.finished_at:
        update_line = (
            f"Last update finished {_format_time(state.finished_at)} "
            f"({state.chunks} chunks)."
        )
    else:
        update_line = "No uploads in this run."
    max_mb = round(settings.admin_max_upload_bytes / (1024 * 1024), 1)
    return (
        "<section class='card' id='resume' data-refresh><h2>Resume</h2><p>"
        f"Current file: {escape(settings.resume_pdf_path.name)}</p><p>Index: "
        f"{escape(index_line)}</p><p>Update: {update_line}</p><form "
        "method='post' action='/admin/resume' "
        "enctype='multipart/form-data'><input type='hidden' name='csrf' "
        f"value='{csrf}'>"
        # The conventional declaration scanners read (the server ignores it
        # and enforces ADMIN_MAX_UPLOAD_BYTES itself).
        "<input type='hidden' name='MAX_FILE_SIZE' "
        f"value='{settings.admin_max_upload_bytes}'>"
        "<label>Upload a new resume PDF (PDF only, up to "
        f"{max_mb:g} MB)<input type='file' name='file' "
        "accept='application/pdf,.pdf' data-max-bytes='"
        f"{settings.admin_max_upload_bytes}' required></label><button "
        "type='submit'>Replace resume and re-index</button></form><p "
        "class='hint'>Visitors see a “new resume coming soon” page until "
        "re-indexing finishes (usually under a minute; the embedding "
        "model's daily free quota applies).</p></section>"
    )


def _messages_section(settings: Settings, principal: Principal) -> str:
    messages_html = "<p>No messages yet.</p>"
    if is_authorized(principal, "admin:read_messages", ADMIN_RESOURCE):
        try:
            messages = list_contact_messages(settings, limit=50)
        except psycopg.Error:
            messages = []
            messages_html = (
                "<p class='error'>Messages are unavailable (database "
                "error).</p>"
            )
        if messages:
            rows = "".join(
                "<tr>"
                "<td>"
                f"{escape(item['created_at'].strftime('%Y-%m-%d %H:%M'))}"
                "</td>"
                f"<td>{escape(item['name'])}</td>"
                f"<td><a href='mailto:{escape(item['email'])}'>"
                f"{escape(item['email'])}</a></td>"
                f"<td class='message'>{escape(item['message'])}</td>"
                f"<td>{'emailed' if item['notified'] else 'stored'}</td>"
                "</tr>"
                for item in messages
            )
            messages_html = (
                "<div class='scroll-box table-scroll' tabindex='0' "
                "aria-label='Contact messages'><table><thead><tr><th>"
                "Received</th><th>Name</th><th>Email</th><th>Message</th>"
                f"<th>Status</th></tr></thead><tbody>{rows}</tbody></table>"
                "</div>"
            )
    return (
        "<section class='card' id='messages' data-refresh><h2>Contact "
        f"messages</h2>{messages_html}</section>"
    )


TRACING_STATUS_TEXT = {
    "on": "On",
    "checking": "Checking…",
    "off": "Off",
    "not configured": "Not configured",
}


def _run_badge(run: dict[str, Any]) -> str:
    """The badge colour for a LangSmith run: blocked, answered or plain."""
    if run["error"] or run["status"] == "error":
        return "blocked"
    return "answered" if run["status"] == "success" else ""


def _trace_row(run: dict[str, Any]) -> str:
    """One LangSmith run as a row of the traces table."""
    started = escape(_ist(run["started"])) if run["started"] else "—"
    took = "" if run["seconds"] is None else f"{run['seconds']} s"
    tokens = "" if run["tokens"] is None else f"{run['tokens']:,}"
    trace = (
        f"<td><a href='{escape(run['url'])}' target='_blank' "
        "rel='noopener noreferrer'>View ↗</a></td>"
        if run["url"]
        else "<td></td>"
    )
    return (
        f"<tr><td>{started}</td><td>{escape(run['name'])}</td>"
        f"<td><span class='badge {_run_badge(run)}'>"
        f"{escape(run['status'])}</span></td>"
        f"<td>{took}</td><td>{tokens}</td>{trace}</tr>"
    )


def _traces_html(overview: Any) -> str:
    """The newest runs as a table, a "no traces yet" note, or nothing."""
    if overview.runs:
        rows = "".join(_trace_row(run) for run in overview.runs)
        return (
            "<div class='scroll-box table-scroll' tabindex='0' "
            "aria-label='Recent LangSmith traces'><table "
            "class='traces'><thead><tr><th>Started</th><th>Run</th><th>"
            "Status</th><th>Took</th><th>Tokens</th><th>Trace</th></tr>"
            f"</thead><tbody>{rows}</tbody></table></div>"
        )
    if not overview.problem:
        return (
            "<p>No traces yet: they appear after the next answer the agent "
            "writes.</p>"
        )
    return ""


def _tracing_facts(overview: Any) -> list[str]:
    """Status light, destination, project and upload errors."""
    details = overview.details
    state = (
        overview.status if overview.status in TRACING_STATUS_TEXT else "off"
    )
    light = {"on": "green", "checking": "yellow"}.get(state, "red")
    errors = int(details.get("tracing_upload_errors", 0) or 0)
    return [
        (
            f"<li><span>Tracing</span><b><span class='light {light}' "
            "aria-hidden='true'></span> "
            f"{escape(TRACING_STATUS_TEXT[state])}</b></li>"
        ),
        (
            "<li><span>Destination</span><b>"
            f"{escape(str(details.get('tracing_destination', '—')))}</b></li>"
        ),
        f"<li><span>Project</span><b>{escape(overview.project)}</b></li>",
        f"<li><span>Upload errors</span><b>{errors}"
        + (
            f" ({escape(str(details.get('tracing_last_error', '')))})"
            if errors
            else ""
        )
        + "</b></li>",
    ]


def _tracing_section() -> str:
    """LangSmith: tracing status and the newest traces, with links
    (app.langsmith_view).
    """
    overview = tracing_overview()
    facts = _tracing_facts(overview)
    link = (
        f"<p><a href='{escape(overview.project_url)}' target='_blank' "
        "rel='noopener noreferrer'>Open the project in LangSmith ↗</a> "
        "<span class='hint'>(sign in with the account that owns the API "
        "key; if LangSmith says “No access to that workspace”, stay in the "
        "workspace it opens and choose Tracing projects → "
        f"{escape(overview.project)})</span></p>"
        if overview.project_url
        else ""
    )
    runs_html = _traces_html(overview)
    problem = (
        f"<p class='error'>{escape(overview.problem)}</p>"
        if overview.problem
        else ""
    )
    return (
        "<section class='card' id='tracing' data-refresh><h2>LangSmith "
        f"tracing</h2><ul class='sources tracing-facts'>{''.join(facts)}</ul>"
        f"{link}{problem}<h3>Latest traces <span class='hint'>· newest "
        f"{len(overview.runs)}</span></h3>{runs_html}<p class='hint'>Each "
        "answer the agent writes is one trace (greetings, stored and cached "
        "answers don't call the model, so they aren't traced). Only run "
        "details are shown here; the question and answer are in LangSmith. "
        "Read through LangSmith's API, refreshed at most every 30 "
        "seconds.</p></section>"
    )


def live_sections(
    settings: Settings, principal: Principal, csrf: str
) -> dict[str, str]:
    """The dashboard sections that refresh on their own, by element id.

    Each one is included only if its own admin policy (RBAC + ABAC) allows it,
    so the live-refresh call (GET /admin/live) never returns more than the
    dashboard."""
    sections: dict[str, str] = {}
    if is_authorized(principal, "admin:view_dashboard", ADMIN_RESOURCE):
        sections["resume"] = _resume_section(settings, csrf)
        sections["messages"] = _messages_section(settings, principal)
    if is_authorized(principal, "admin:read_feedback", ADMIN_RESOURCE):
        sections["feedback"] = _feedback_section(settings)
    if is_authorized(principal, "admin:view_tracing", ADMIN_RESOURCE):
        sections["tracing"] = _tracing_section()
    if is_authorized(principal, "admin:view_dashboard", ADMIN_RESOURCE):
        # The notes need the dashboard grant; each button checks its own.
        sections["maintenance"] = _maintenance_section(
            settings, principal, csrf
        )
    if is_authorized(principal, "admin:manage_certificates", ADMIN_RESOURCE):
        sections["certificates"] = (
            "<div id='certificates' "
            f"data-refresh>{_certificates_section(settings, csrf)}</div>"
        )
    return sections


def _dashboard(
    request: Request, settings: Settings, principal: Principal
) -> HTMLResponse:
    csrf = escape(_csrf_token(request))
    welcome = bool(request.session.pop("admin_welcome", False))
    sections = live_sections(settings, principal, csrf)

    return _page(
        "Admin",
        "<header><h1>Resume admin</h1><form method='post' "
        "action='/admin/logout'><input type='hidden' name='csrf' "
        f"value='{csrf}'><button type='submit' class='quiet'>Sign out "
        f"{escape(principal.subject)}</button></form></header>"
        f"{_stats_section(settings, principal, csrf)}"
        + _office(
            "desk",
            [("manager", AGENT_WELCOME if welcome else AGENT_BACK)],
            welcome=welcome,
        )
        + "".join(
            sections.get(key, "")
            for key in ("resume", "messages", "feedback", "tracing")
        )
        + (
            _chats_section(settings)
            if is_authorized(principal, "admin:read_chats", ADMIN_RESOURCE)
            else ""
        )
        + sections.get("certificates", ""),
        script=True,
    )


@router.get("/admin", include_in_schema=False)
def admin_home(request: Request, settings: SettingsDep) -> HTMLResponse:
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    principal = admin_principal(request)
    if principal is None or not is_authorized(
        principal, "admin:view_dashboard", ADMIN_RESOURCE
    ):
        # Opened directly without a valid sign-in: no sign-in form here, just
        # "Not allowed". The admin signs in from the home page's lock button.
        request.session.pop("admin_subject", None)
        return not_allowed_page(settings.stop_page_redirect_seconds)
    return _dashboard(request, settings, principal)


LOGIN_CSRF_COOKIE = "admin_login_csrf"
LOGIN_CSRF_BYTES = 24
# secrets.token_urlsafe(24): 32 URL-safe base64 characters, no padding.
LOGIN_CSRF_TOKEN = re.compile(r"[A-Za-z0-9_-]{32}")
TOO_MANY_FAILURES_MESSAGE = (
    "Too many failed attempts. Start a new browser session."
)
LOGIN_PAUSED_MESSAGE = (
    "Too many failed sign-in attempts. Try again in 15 minutes."
)
INCORRECT_LOGIN_MESSAGE = "Incorrect username or password."


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


def require_sign_in_popup(request: Request, settings: SettingsDep) -> None:
    """Access rule for /admin/session, which runs before sign-in (so it can't
    require one): the admin must be configured (else 404), and only this site's
    own pages may call it (else 403). Browsers always send Sec-Fetch-Site, so
    another origin, or the address typed in or bookmarked, never gets the
    token."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if request.headers.get("sec-fetch-site") != "same-origin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)


def require_session_csrf(
    request: Request, csrf: Annotated[str, Form(max_length=64)]
) -> None:
    """Access rule for /admin/logout: the form's CSRF token must match this
    browser's session, so no other site can sign the admin out."""
    _check_csrf(request, csrf)


@router.get(
    "/admin/session",
    include_in_schema=False,
    dependencies=[Depends(require_sign_in_popup)],
)
def admin_session(request: Request, settings: SettingsDep) -> JSONResponse:
    """Form token for the homepage sign-in popup (same-origin fetch only).

    Public on purpose: it runs before sign-in and hands out only the sign-in
    form's CSRF token and whether this browser is signed in, no admin data.
    The access rule is the route's dependency, require_sign_in_popup.
    """
    principal = admin_principal(request)
    # Double-submit token in its own cookie. The session cookie can't hold it:
    # Starlette rewrites the whole session cookie on every response, so a
    # slower request started before this one (e.g. /api/session on page load)
    # would overwrite it and the popup's sign-in would fail with 403. A token
    # already issued (another tab) is reused so tabs don't invalidate each
    # other, but only if it has the exact shape we issue. The cookie is only
    # ever written with a server-generated value, never with what the browser
    # sent.
    existing = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    reuse = LOGIN_CSRF_TOKEN.fullmatch(existing) is not None
    fresh = secrets.token_urlsafe(LOGIN_CSRF_BYTES)
    response = JSONResponse(
        {
            "csrf": existing if reuse else fresh,
            "signed_in": principal is not None,
        },
        headers={"Cache-Control": "no-store"},
    )
    if not reuse:
        response.set_cookie(
            LOGIN_CSRF_COOKIE,
            fresh,
            max_age=3600,
            path="/admin",
            httponly=True,
            samesite="strict",
            secure=settings.session_cookie_secure,
        )
    return response


def _check_login_csrf(request: Request, token: str) -> None:
    """Accept only the popup's token (issued by GET /admin/session,
    same-origin).
    """
    cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    if not (cookie_token and hmac.compare_digest(cookie_token, token)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)


@router.post("/admin/login", include_in_schema=False)
def admin_login(
    request: Request,
    settings: SettingsDep,
    username: Annotated[str, Form(max_length=254)],
    password: Annotated[str, Form(max_length=256)],
    csrf: Annotated[str, Form(max_length=64)],
) -> Any:
    """Sign in, from the home page's popup only (it asks for JSON). A plain
    form post (no JavaScript, or typed by hand) gets the "Not allowed" page."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if not _wants_json(request):
        return not_allowed_page(settings.stop_page_redirect_seconds)
    _check_login_csrf(request, csrf)

    def failure(message: str, code: int) -> Any:
        body: dict[str, Any] = {"ok": False, "error": message}
        if message == LOGIN_PAUSED_MESSAGE:
            body["paused"] = True  # the popup's bouncer says "15 minutes"
        return JSONResponse(body, status_code=code)

    failures = int(request.session.get("admin_failures", 0))
    if failures >= MAX_LOGIN_FAILURES:
        return failure(
            TOO_MANY_FAILURES_MESSAGE, status.HTTP_429_TOO_MANY_REQUESTS
        )
    client = request.client.host if request.client else "unknown"
    now = time.monotonic()
    if _login_throttled(client, now):
        logger.warning("Admin sign-in paused: too many failed attempts.")
        return failure(LOGIN_PAUSED_MESSAGE, status.HTTP_429_TOO_MANY_REQUESTS)
    username_ok = hmac.compare_digest(
        username.strip().casefold(), settings.admin_username.strip().casefold()
    )
    password_ok = verify_password(password, settings.admin_password_hash)
    if not (username_ok and password_ok):
        request.session["admin_failures"] = failures + 1
        _record_login_failure(client, now)
        return failure(INCORRECT_LOGIN_MESSAGE, status.HTTP_401_UNAUTHORIZED)
    request.session.pop("admin_failures", None)
    request.session["admin_subject"] = settings.admin_username
    request.session["admin_login_at"] = time.time()
    request.session["admin_csrf"] = secrets.token_urlsafe(
        24
    )  # rotate on login
    request.session["admin_welcome"] = (
        True  # the Admin agent welcomes the admin once
    )
    response = JSONResponse({"ok": True, "redirect": "/admin"})
    response.delete_cookie(LOGIN_CSRF_COOKIE, path="/admin")  # single use
    return response


@router.post(
    "/admin/logout",
    include_in_schema=False,
    dependencies=[Depends(require_session_csrf)],
)
def admin_logout(request: Request) -> RedirectResponse:
    # No admin check on purpose: it only clears this browser's own session, so
    # a signed-out visitor gets nothing from it. The CSRF check is the route's
    # dependency, require_session_csrf.
    for key in (
        "admin_subject",
        "admin_login_at",
        "admin_csrf",
        "admin_welcome",
    ):
        request.session.pop(key, None)
    return RedirectResponse("/admin", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/resume", include_in_schema=False)
async def admin_upload_resume(
    request: Request,
    settings: SettingsDep,
    file: Annotated[UploadFile, File()],
    csrf: Annotated[str, Form(max_length=64)],
) -> Any:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:upload_resume")
    try:
        check_upload_type(file.content_type, file.filename)
        data = await file.read(settings.admin_max_upload_bytes + 1)
        validate_resume_pdf(data, settings.admin_max_upload_bytes)
        start_resume_update(settings, data)
    except ResumeUploadError as error:
        message = UPLOAD_ERRORS.get(
            error.code, "The upload could not be processed."
        )
        return _page(
            "Upload failed",
            f"<p class='error'>{escape(message)}</p><p><a "
            "href='/admin'>Back</a></p>",
        )
    logger.info("Resume upload accepted from the admin (%d bytes).", len(data))
    return RedirectResponse("/admin", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/db-refresh", include_in_schema=False)
def admin_db_refresh(
    request: Request,
    settings: SettingsDep,
    csrf: Annotated[str, Form(max_length=64)],
) -> RedirectResponse:
    """Prune and compact the database now (the same refresh as at the size
    limit).
    """
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    _check_csrf(request, csrf)
    _require_admin(request, "admin:refresh_database")
    if start_admin_refresh(
        settings.database_url, settings.db_refresh_keep_days
    ):
        logger.info("Database refresh started by the admin.")
    return RedirectResponse(
        "/admin#stats", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/admin/ip-data-refresh", include_in_schema=False)
def admin_ip_data_refresh(
    request: Request,
    settings: SettingsDep,
    csrf: Annotated[str, Form(max_length=64)],
) -> RedirectResponse:
    """Download and reload the IP location data now, in the background."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    _check_csrf(request, csrf)
    _require_admin(request, "admin:refresh_ip_data")
    if start_admin_ip_import(settings):
        logger.info("IP location import started by the admin.")
    return RedirectResponse(
        "/admin#stats", status_code=status.HTTP_303_SEE_OTHER
    )


@router.get("/admin/status", include_in_schema=False)
def admin_status(request: Request) -> dict[str, Any]:
    _require_admin(request, "admin:view_dashboard")
    state = UPDATE_STATE
    return {
        "in_progress": state.in_progress,
        "started_at": state.started_at,
        "finished_at": state.finished_at,
        "error": state.error,
        "chunks": state.chunks,
    }


@router.get("/admin/chats", include_in_schema=False)
def admin_chats(request: Request, settings: SettingsDep) -> JSONResponse:
    """Live chat history for the dashboard (polled by static/admin.js)."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    _require_admin(request, "admin:read_chats")
    return JSONResponse(
        chat_payload(settings), headers={"Cache-Control": "no-store"}
    )


@router.get("/admin/live", include_in_schema=False)
def admin_live(request: Request, settings: SettingsDep) -> JSONResponse:
    """Live refresh for the dashboard (polled by static/admin.js): answer
    feedback, contact messages, resume status and certificates, as HTML by
    section id.

    RBAC + ABAC: needs the admin:live_refresh grant (admin role, maintenance
    purpose, internal clearance, a real login under 8 hours old), and each
    section is included only if its own read policy allows it too."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    principal = _require_admin(request, "admin:live_refresh")
    csrf = escape(_csrf_token(request))
    return JSONResponse(
        {"sections": live_sections(settings, principal, csrf)},
        headers={"Cache-Control": "no-store"},
    )


@router.get("/admin/stats", include_in_schema=False)
def admin_stats(request: Request, settings: SettingsDep) -> JSONResponse:
    """Today's calls and the visitor counts (polled by static/admin.js)."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    principal = _require_admin(request, "admin:view_dashboard")
    return JSONResponse(
        stats_payload(settings, principal),
        headers={"Cache-Control": "no-store"},
    )


XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def report_filename(made_at: datetime) -> str:
    """``report_<date>_<time>_IST.xlsx`` in IST, e.g.
    report_2026-12-18_17-05-09_IST.xlsx (hyphens in the time: a colon is not
    allowed in Windows file names)."""
    return f"report_{made_at.astimezone(IST):%Y-%m-%d_%H-%M-%S}_IST.xlsx"


REPORT_GRANTS = (
    "admin:export_reports",
    "admin:view_dashboard",
    "admin:view_llm_usage",
    "admin:read_feedback",
)


@router.get("/admin/reports.xlsx", include_in_schema=False)
def admin_reports_workbook(
    request: Request, settings: SettingsDep
) -> Response:
    """Every report in one Excel workbook (app.reports_export).

    RBAC + ABAC: its own grant, plus the grants of the dashboard parts it holds
    (LLM call counts, answer feedback), so it never shows more than the
    dashboard."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    for action in REPORT_GRANTS:
        _require_admin(request, action)
    now = datetime.now(
        IST
    )  # the file is named by the IST date and time it was made
    try:
        body = build_reports_workbook(settings.database_url, now.date())
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reports unavailable (database error).",
        ) from error
    return Response(
        content=body,
        media_type=XLSX_TYPE,
        headers={
            "Content-Disposition": "attachment; "
            f'filename="{report_filename(now)}"',
            "Cache-Control": "no-store",
        },
    )


# --- certificates
# ----------------------------------------------------------------


def _certificates_section(settings: Settings, csrf: str) -> str:
    try:
        pending = list_certificates(settings, status="pending")
        approved = list_certificates(settings, status="approved")
    except psycopg.Error:
        return (
            "<section class='card'><h2>Certificates</h2><p "
            "class='error'>Unavailable.</p></section>"
        )

    def fields(item: Any | None = None) -> str:
        name = escape(item.name) if item else ""
        issuer = escape(item.issuer) if item else ""
        url = escape(item.url) if item else ""
        kind = item.kind if item else "certification"
        options = "".join(
            f"<option value='{value}'{' selected' if value == kind else ''}>"
            f"{value.title()}</option>"
            for value in ("certification", "publication")
        )
        return (
            f"<input type='hidden' name='csrf' value='{csrf}'><label>Name"
            f"<input name='name' value='{name}' maxlength='200' "
            "required></label><label>Issuer<input name='issuer' "
            f"value='{issuer}' maxlength='100' required></label><label>URL "
            "(icon is fetched from it)<input name='url' type='url' "
            f"value='{url}' pattern='https://.*' maxlength='500' "
            "required></label><label>Type<select "
            f"name='kind'>{options}</select></label>"
        )

    pending_html = (
        "".join(
            "<div class='review'><form method='post' "
            f"action='/admin/certificates/{item.id}/approve'>{fields(item)}"
            "<button type='submit'>Approve and publish</button></form><form "
            f"method='post' action='/admin/certificates/{item.id}/reject'>"
            f"<input type='hidden' name='csrf' value='{csrf}'><button "
            "type='submit' class='quiet'>Reject</button></form></div>"
            for item in pending
        )
        or "<p class='hint'>Nothing waiting for review.</p>"
    )
    approved_html = (
        "".join(
            f"<li><img src='/api/certificates/{item.id}/icon' alt='' "
            f"width='16' height='16'> {escape(item.name)} <span "
            f"class='hint'>· {escape(item.issuer)}</span><form method='post' "
            f"action='/admin/certificates/{item.id}/reject' "
            "class='inline'><input type='hidden' name='csrf' "
            f"value='{csrf}'><button type='submit' "
            "class='quiet'>Remove</button></form></li>"
            for item in approved
        )
        or "<li class='hint'>No published certificates yet.</li>"
    )
    return (
        "<section class='card'><h2>Certificates</h2><h3>Extracted from the "
        f"PDF, awaiting review ({len(pending)})</h3><p "
        "class='hint'>Extraction output is never published until you "
        "approve it. Check the name, issuer, and URL first.</p><div "
        f"class='scroll-box'>{pending_html}</div><form method='post' "
        "action='/admin/certificates/extract'><input type='hidden' "
        f"name='csrf' value='{csrf}'><button type='submit' "
        "class='quiet'>Re-scan current PDF for "
        "certificates</button></form><h3>Published "
        f"({len(approved)})</h3><ul class='cert-admin "
        f"scroll-box'>{approved_html}</ul><h3>Add a certificate</h3><form "
        f"method='post' action='/admin/certificates'>{fields()}<button "
        "type='submit'>Add and publish</button></form></section>"
    )


def _certificate_form(
    name: str, issuer: str, url: str, kind: str
) -> CertificateIn:
    try:
        return CertificateIn(name=name, issuer=issuer, url=url, kind=kind)
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Check the certificate fields (the URL must start with "
            "https://).",
        ) from error


CertField = Annotated[str, Form(max_length=500)]


@router.post("/admin/certificates", include_in_schema=False)
def admin_add_certificate(
    request: Request,
    settings: SettingsDep,
    csrf: CertField,
    name: CertField,
    issuer: CertField,
    url: CertField,
    kind: CertField = "certification",
) -> RedirectResponse:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:manage_certificates")
    add_certificate(settings, _certificate_form(name, issuer, url, kind))
    return RedirectResponse(
        "/admin#certificates", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post(
    "/admin/certificates/{certificate_id}/approve", include_in_schema=False
)
def admin_approve_certificate(
    certificate_id: int,
    request: Request,
    settings: SettingsDep,
    csrf: CertField,
    name: CertField,
    issuer: CertField,
    url: CertField,
    kind: CertField = "certification",
) -> RedirectResponse:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:manage_certificates")
    approve_certificate(
        settings, certificate_id, _certificate_form(name, issuer, url, kind)
    )
    return RedirectResponse(
        "/admin#certificates", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post(
    "/admin/certificates/{certificate_id}/reject", include_in_schema=False
)
def admin_reject_certificate(
    certificate_id: int,
    request: Request,
    settings: SettingsDep,
    csrf: CertField,
) -> RedirectResponse:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:manage_certificates")
    reject_certificate(settings, certificate_id)
    return RedirectResponse(
        "/admin#certificates", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/admin/certificates/extract", include_in_schema=False)
def admin_extract_certificates(
    request: Request, settings: SettingsDep, csrf: CertField
) -> RedirectResponse:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:manage_certificates")
    sync_extracted_certificates(settings)
    return RedirectResponse(
        "/admin#certificates", status_code=status.HTTP_303_SEE_OTHER
    )
