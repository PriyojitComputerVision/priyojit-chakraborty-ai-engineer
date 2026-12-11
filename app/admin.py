"""Password-protected admin panel.

* ``GET  /admin``         login form, or the dashboard once signed in
* ``POST /admin/login``   username + password (PBKDF2-hashed in .env)
* ``POST /admin/logout``
* ``POST /admin/resume``  upload a new resume PDF: validated, swapped in
  atomically, and re-indexed in the background. While that runs, the public
  site shows the "new resume coming soon" page.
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
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import ValidationError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.access_control import Principal, Resource, is_authorized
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
from app.settings import Settings
from app.storage import storage_is_source_of_truth, upload_resume_pdf
from app.usage import IST

logger = logging.getLogger(__name__)
router = APIRouter()

PBKDF2_ITERATIONS = 390_000
MAX_LOGIN_FAILURES = 5
ADMIN_RESOURCE = Resource(name="admin_panel", classification="internal")


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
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


# Fixed, user-facing upload errors. The page shows these strings, never the text
# of an exception (which could expose internals).
UPLOAD_ERRORS: dict[str, str] = {
    "too_large": "The PDF is larger than the upload limit.",
    "not_pdf": "The file is not a PDF.",
    "encrypted": "Encrypted PDFs are not supported.",
    "unreadable": "The PDF could not be read.",
    "no_text": "The PDF has no extractable text; export it with selectable text.",
    "busy": "A resume update is already running.",
    "wrong_type": "Only PDF files can be uploaded (a .pdf file of type application/pdf).",
    "storage": (
        "The new resume couldn't be saved to storage, so it was not published; the "
        "previous resume is still live. Check the storage settings and try again."
    ),
}
UPDATE_FAILED_MESSAGE = (
    "Re-indexing failed, so the previous resume was restored; see the server logs."
)

# What a browser declares for a PDF. Declared types can be faked, so the content
# is checked too (it must start with the PDF signature, then pypdf must read it).
PDF_CONTENT_TYPES = frozenset({"application/pdf", "application/x-pdf"})


def check_upload_type(content_type: str | None, filename: str | None) -> None:
    """Reject anything not declared as a PDF (MIME type and .pdf name)."""
    declared = (content_type or "").split(";", 1)[0].strip().casefold()
    if declared not in PDF_CONTENT_TYPES or not (filename or "").casefold().endswith(".pdf"):
        raise ResumeUploadError("wrong_type")


class ResumeUploadError(ValueError):
    """A rejected upload; ``code`` is a key of ``UPLOAD_ERRORS``."""

    def __init__(self, code: str) -> None:
        super().__init__(UPLOAD_ERRORS[code])
        self.code = code


def validate_resume_pdf(data: bytes, max_bytes: int) -> int:
    """Return the page count of a valid, text-bearing PDF or raise ResumeUploadError."""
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
            # New certificates in the uploaded PDF go to the review queue (pending).
            sync_extracted_certificates(settings)
        except Exception:
            logger.exception("Certificate extraction failed after resume upload.")
        if backup is not None:
            backup.unlink(missing_ok=True)
    except Exception:
        # Details go to the (redacted) server log only; the dashboard shows a fixed text.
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
                    logger.exception("Could not restore the previous resume in storage.")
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
        backup = target.with_suffix(".previous.pdf") if target.is_file() else None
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
                logger.exception("Resume upload to storage failed; keeping the previous PDF.")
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
        target=_run_resume_update, args=(settings, backup), daemon=True, name="resume-update"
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
    if principal is None or not is_authorized(principal, action, ADMIN_RESOURCE):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin sign-in required.")
    return principal


def _csrf_token(request: Request) -> str:
    return request.session.setdefault("admin_csrf", secrets.token_urlsafe(24))


def _check_csrf(request: Request, token: str) -> None:
    expected = request.session.get("admin_csrf")
    if not expected or not hmac.compare_digest(str(expected), token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid form token.")


def _settings() -> Settings:
    return Settings()


SettingsDep = Annotated[Settings, Depends(_settings)]


# --- pages ---------------------------------------------------------------------


# Back returns to the previous page on this site (admin.js); without JavaScript,
# or when the visitor arrived from elsewhere, both links go to the homepage.
ADMIN_NAV = (
    "<nav class='admin-nav' aria-label='Admin navigation'>"
    "<a href='/' class='nav-back' data-back>← Back</a>"
    "<a href='/' class='nav-home'>Home</a>"
    "</nav>"
)


def _page(title: str, body: str, script: bool = False) -> HTMLResponse:
    # admin.js runs on every admin page (Back link); `script` is kept for callers.
    del script
    return HTMLResponse(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<meta name='robots' content='noindex'>"
        f"<title>{escape(title)}</title>"
        f"<link rel='stylesheet' href='{asset_url('admin.css')}'>"
        f"<script src='{asset_url('admin.js')}' defer></script>"
        "</head>"
        f"<body><main class='admin'>{ADMIN_NAV}{body}</main></body></html>"
    )


def _login_page(request: Request, error: str = "") -> HTMLResponse:
    note = f"<p class='error'>{escape(error)}</p>" if error else ""
    return _page(
        "Admin sign in",
        "<h1>Admin sign in</h1>"
        f"{note}"
        "<form method='post' action='/admin/login' class='card'>"
        f"<input type='hidden' name='csrf' value='{escape(_csrf_token(request))}'>"
        "<label>Username<input name='username' autocomplete='username' required></label>"
        "<label>Password<input name='password' type='password' "
        "autocomplete='current-password' required></label>"
        "<button type='submit'>Sign in</button></form>",
    )


def _format_time(value: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value)) if value else "-"


def _ist(value: datetime) -> str:
    return value.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def chat_payload(settings: Settings) -> dict[str, Any]:
    """Chat history as plain JSON data: used for the first render and live updates."""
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
        return "<p class='hint'>Chat history is turned off (CHAT_LOG_MAX_CONVERSATIONS=0).</p>"
    if payload["status"] == "error":
        return "<p class='error'>Chats are unavailable (database error).</p>"
    if not payload["conversations"]:
        return "<p>No chats yet.</p>"
    blocks = []
    for conversation in payload["conversations"]:
        turns = conversation["turns"]
        items = "".join(
            "<div class='chat-turn'>"
            f"<p class='q'>{escape(turn['question'])}</p>"
            f"<p class='a'>{escape(turn['answer'])}</p>"
            "<div class='chat-meta'>"
            f"<span>{escape(turn['label'])}</span>"
            f"<span class='badge {escape(turn['outcome'].split(':')[0])}'>{escape(turn['outcome'].replace('_', ' '))}</span>"
            + (
                f"<span>pages {escape(', '.join(str(page) for page in turn['pages']))}</span>"
                if turn["pages"]
                else ""
            )
            + "</div></div>"
            for turn in turns
        )
        blocks.append(
            f"<details data-session='{escape(conversation['session'])}'><summary>"
            f"<strong>{escape(conversation['last_label'])}</strong>"
            f"<span class='first-q'>{escape(turns[0]['question'])}</span>"
            f"<span class='badge'>{len(turns)} question{'s' if len(turns) != 1 else ''}</span>"
            f"<span class='hint'>session {escape(conversation['session'])}</span>"
            f"</summary>{items}</details>"
        )
    return "".join(blocks)


def _chats_section(settings: Settings) -> str:
    payload = chat_payload(settings)
    return (
        "<section class='card' id='chats'>"
        f"<h2>Visitor chats <span class='hint'>· latest {payload['limit']} conversations</span>"
        " <span class='live' id='chat-live' hidden>● live</span></h2>"
        "<p class='hint'>Updates on its own every few seconds. Questions are stored after the input "
        "guardrails (emails, phone numbers and other personal data are already redacted; blocked "
        "prompts are not stored). Sessions are shown as a one-way hash. Older conversations are "
        "deleted automatically.</p>"
        f"<div class='chat-log' id='chat-log' data-src='/admin/chats'>{_chat_log_html(payload)}</div>"
        "</section>"
    )


def _dashboard(request: Request, settings: Settings, principal: Principal) -> HTMLResponse:
    from app.index_sync import read_index_status

    csrf = escape(_csrf_token(request))
    try:
        index = read_index_status(settings)
        index_line = (
            f"{index.chunk_count} chunks indexed; "
            + ("up to date with the current PDF." if index.is_current else "OUT OF DATE.")
        )
    except (psycopg.Error, OSError) as error:
        index_line = f"Unavailable ({type(error).__name__})."

    state = UPDATE_STATE
    if state.in_progress:
        update_line = f"Re-indexing since {_format_time(state.started_at)}…"
    elif state.error:
        update_line = f"Last update failed: {escape(state.error)} (previous PDF restored)."
    elif state.finished_at:
        update_line = f"Last update finished {_format_time(state.finished_at)} ({state.chunks} chunks)."
    else:
        update_line = "No uploads in this run."

    messages_html = "<p>No messages yet.</p>"
    if is_authorized(principal, "admin:read_messages", ADMIN_RESOURCE):
        try:
            messages = list_contact_messages(settings, limit=50)
        except psycopg.Error:
            messages = []
            messages_html = "<p class='error'>Messages are unavailable (database error).</p>"
        if messages:
            rows = "".join(
                "<tr>"
                f"<td>{escape(item['created_at'].strftime('%Y-%m-%d %H:%M'))}</td>"
                f"<td>{escape(item['name'])}</td>"
                f"<td><a href='mailto:{escape(item['email'])}'>{escape(item['email'])}</a></td>"
                f"<td class='message'>{escape(item['message'])}</td>"
                f"<td>{'emailed' if item['notified'] else 'stored'}</td>"
                "</tr>"
                for item in messages
            )
            messages_html = (
                "<table><thead><tr><th>Received</th><th>Name</th><th>Email</th>"
                f"<th>Message</th><th>Status</th></tr></thead><tbody>{rows}</tbody></table>"
            )

    return _page(
        "Admin",
        "<header><h1>Resume admin</h1>"
        f"<form method='post' action='/admin/logout'><input type='hidden' name='csrf' value='{csrf}'>"
        f"<button type='submit' class='quiet'>Sign out {escape(principal.subject)}</button></form></header>"
        "<section class='card'><h2>Resume</h2>"
        f"<p>Current file: {escape(settings.resume_pdf_path.name)}</p>"
        f"<p>Index: {escape(index_line)}</p><p>Update: {update_line}</p>"
        "<form method='post' action='/admin/resume' enctype='multipart/form-data'>"
        f"<input type='hidden' name='csrf' value='{csrf}'>"
        "<label>Upload a new resume PDF<input type='file' name='file' accept='application/pdf,.pdf' required></label>"
        "<button type='submit'>Replace resume and re-index</button></form>"
        "<p class='hint'>Visitors see a “new resume coming soon” page until re-indexing finishes "
        "(usually under a minute; the embedding model's daily free quota applies).</p></section>"
        f"<section class='card' id='messages'><h2>Contact messages</h2>{messages_html}</section>"
        + (
            _chats_section(settings)
            if is_authorized(principal, "admin:read_chats", ADMIN_RESOURCE)
            else ""
        )
        + (
            f"<div id='certificates'>{_certificates_section(settings, csrf)}</div>"
            if is_authorized(principal, "admin:manage_certificates", ADMIN_RESOURCE)
            else ""
        ),
        script=True,
    )


@router.get("/admin", include_in_schema=False)
def admin_home(request: Request, settings: SettingsDep) -> HTMLResponse:
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    principal = admin_principal(request)
    if principal is None or not is_authorized(principal, "admin:view_dashboard", ADMIN_RESOURCE):
        request.session.pop("admin_subject", None)
        return _login_page(request)
    return _dashboard(request, settings, principal)


LOGIN_CSRF_COOKIE = "admin_login_csrf"
LOGIN_CSRF_BYTES = 24
# secrets.token_urlsafe(24): 32 URL-safe base64 characters, no padding.
LOGIN_CSRF_TOKEN = re.compile(r"[A-Za-z0-9_-]{32}")
TOO_MANY_FAILURES_MESSAGE ="Too many failed attempts. Start a new browser session."
INCORRECT_LOGIN_MESSAGE = "Incorrect username or password."


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


@router.get("/admin/session", include_in_schema=False)
def admin_session(request: Request, settings: SettingsDep) -> JSONResponse:
    """Form token for the homepage sign-in popup (same-origin fetch only)."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    # Browsers always send Sec-Fetch-Site; only this site's own pages may read
    # the token, never another origin or a typed-in/bookmarked URL.
    if request.headers.get("sec-fetch-site") != "same-origin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)
    principal = admin_principal(request)
    # Double-submit token in its own cookie. The session cookie can't hold it:
    # Starlette rewrites the whole session cookie on every response, so a slower
    # request started before this one (e.g. /api/session on page load) would
    # overwrite it and the popup's sign-in would fail with 403.
    # A token already issued (another tab) is reused so tabs don't invalidate each
    # other, but only if it has the exact shape we issue. The cookie is only ever
    # written with a server-generated value, never with what the browser sent.
    existing = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    reuse = LOGIN_CSRF_TOKEN.fullmatch(existing) is not None
    fresh = secrets.token_urlsafe(LOGIN_CSRF_BYTES)
    response = JSONResponse(
        {"csrf": existing if reuse else fresh, "signed_in": principal is not None},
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
    """Accept the popup's cookie token or the /admin form's session token."""
    cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    if cookie_token and hmac.compare_digest(cookie_token, token):
        return
    _check_csrf(request, token)


@router.post("/admin/login", include_in_schema=False)
def admin_login(
    request: Request,
    settings: SettingsDep,
    username: Annotated[str, Form(max_length=254)],
    password: Annotated[str, Form(max_length=256)],
    csrf: Annotated[str, Form(max_length=64)],
) -> Any:
    """Sign in. The homepage popup asks for JSON; the no-JS form gets HTML."""
    if not _admin_enabled(settings):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    _check_login_csrf(request, csrf)
    as_json = _wants_json(request)

    def failure(message: str, code: int) -> Any:
        if as_json:
            return JSONResponse({"ok": False, "error": message}, status_code=code)
        return _login_page(request, message)

    failures = int(request.session.get("admin_failures", 0))
    if failures >= MAX_LOGIN_FAILURES:
        return failure(TOO_MANY_FAILURES_MESSAGE, status.HTTP_429_TOO_MANY_REQUESTS)
    username_ok = hmac.compare_digest(
        username.strip().casefold(), settings.admin_username.strip().casefold()
    )
    password_ok = verify_password(password, settings.admin_password_hash)
    if not (username_ok and password_ok):
        request.session["admin_failures"] = failures + 1
        return failure(INCORRECT_LOGIN_MESSAGE, status.HTTP_401_UNAUTHORIZED)
    request.session.pop("admin_failures", None)
    request.session["admin_subject"] = settings.admin_username
    request.session["admin_login_at"] = time.time()
    request.session["admin_csrf"] = secrets.token_urlsafe(24)  # rotate on login
    response: Any = (
        JSONResponse({"ok": True, "redirect": "/admin"})
        if as_json
        else RedirectResponse("/admin", status_code=status.HTTP_303_SEE_OTHER)
    )
    response.delete_cookie(LOGIN_CSRF_COOKIE, path="/admin")  # single use
    return response


@router.post("/admin/logout", include_in_schema=False)
def admin_logout(request: Request, csrf: Annotated[str, Form(max_length=64)]) -> RedirectResponse:
    _check_csrf(request, csrf)
    for key in ("admin_subject", "admin_login_at", "admin_csrf"):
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
        message = UPLOAD_ERRORS.get(error.code, "The upload could not be processed.")
        return _page(
            "Upload failed",
            f"<p class='error'>{escape(message)}</p><p><a href='/admin'>Back</a></p>",
        )
    logger.info("Resume upload accepted from the admin (%d bytes).", len(data))
    return RedirectResponse("/admin", status_code=status.HTTP_303_SEE_OTHER)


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
    return JSONResponse(chat_payload(settings), headers={"Cache-Control": "no-store"})


# --- certificates ----------------------------------------------------------------


def _certificates_section(settings: Settings, csrf: str) -> str:
    try:
        pending = list_certificates(settings, status="pending")
        approved = list_certificates(settings, status="approved")
    except psycopg.Error:
        return "<section class='card'><h2>Certificates</h2><p class='error'>Unavailable.</p></section>"

    def fields(item: Any | None = None) -> str:
        name = escape(item.name) if item else ""
        issuer = escape(item.issuer) if item else ""
        url = escape(item.url) if item else ""
        kind = item.kind if item else "certification"
        options = "".join(
            f"<option value='{value}'{' selected' if value == kind else ''}>{value.title()}</option>"
            for value in ("certification", "publication")
        )
        return (
            f"<input type='hidden' name='csrf' value='{csrf}'>"
            f"<label>Name<input name='name' value='{name}' maxlength='200' required></label>"
            f"<label>Issuer<input name='issuer' value='{issuer}' maxlength='100' required></label>"
            f"<label>URL (icon is fetched from it)<input name='url' type='url' value='{url}' "
            "pattern='https://.*' maxlength='500' required></label>"
            f"<label>Type<select name='kind'>{options}</select></label>"
        )

    pending_html = "".join(
        "<div class='review'>"
        f"<form method='post' action='/admin/certificates/{item.id}/approve'>{fields(item)}"
        "<button type='submit'>Approve and publish</button></form>"
        f"<form method='post' action='/admin/certificates/{item.id}/reject'>"
        f"<input type='hidden' name='csrf' value='{csrf}'>"
        "<button type='submit' class='quiet'>Reject</button></form></div>"
        for item in pending
    ) or "<p class='hint'>Nothing waiting for review.</p>"
    approved_html = "".join(
        "<li>"
        f"<img src='/api/certificates/{item.id}/icon' alt='' width='16' height='16'> "
        f"{escape(item.name)} <span class='hint'>· {escape(item.issuer)}</span>"
        f"<form method='post' action='/admin/certificates/{item.id}/reject' class='inline'>"
        f"<input type='hidden' name='csrf' value='{csrf}'>"
        "<button type='submit' class='quiet'>Remove</button></form></li>"
        for item in approved
    ) or "<li class='hint'>No published certificates yet.</li>"
    return (
        "<section class='card'><h2>Certificates</h2>"
        f"<h3>Extracted from the PDF, awaiting review ({len(pending)})</h3>"
        "<p class='hint'>Extraction output is never published until you approve it. "
        "Check the name, issuer, and URL first.</p>"
        f"{pending_html}"
        f"<form method='post' action='/admin/certificates/extract'><input type='hidden' name='csrf' value='{csrf}'>"
        "<button type='submit' class='quiet'>Re-scan current PDF for certificates</button></form>"
        f"<h3>Published ({len(approved)})</h3><ul class='cert-admin'>{approved_html}</ul>"
        "<h3>Add a certificate</h3>"
        f"<form method='post' action='/admin/certificates'>{fields()}"
        "<button type='submit'>Add and publish</button></form></section>"
    )


def _certificate_form(
    name: str, issuer: str, url: str, kind: str
) -> CertificateIn:
    try:
        return CertificateIn(name=name, issuer=issuer, url=url, kind=kind)
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Check the certificate fields (the URL must start with https://).",
        ) from error


CertField = Annotated[str, Form(max_length=500)]


@router.post("/admin/certificates", include_in_schema=False)
def admin_add_certificate(
    request: Request, settings: SettingsDep, csrf: CertField,
    name: CertField, issuer: CertField, url: CertField, kind: CertField = "certification",
) -> RedirectResponse:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:manage_certificates")
    add_certificate(settings, _certificate_form(name, issuer, url, kind))
    return RedirectResponse("/admin#certificates", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/certificates/{certificate_id}/approve", include_in_schema=False)
def admin_approve_certificate(
    certificate_id: int, request: Request, settings: SettingsDep, csrf: CertField,
    name: CertField, issuer: CertField, url: CertField, kind: CertField = "certification",
) -> RedirectResponse:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:manage_certificates")
    approve_certificate(settings, certificate_id, _certificate_form(name, issuer, url, kind))
    return RedirectResponse("/admin#certificates", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/certificates/{certificate_id}/reject", include_in_schema=False)
def admin_reject_certificate(
    certificate_id: int, request: Request, settings: SettingsDep, csrf: CertField
) -> RedirectResponse:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:manage_certificates")
    reject_certificate(settings, certificate_id)
    return RedirectResponse("/admin#certificates", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/admin/certificates/extract", include_in_schema=False)
def admin_extract_certificates(
    request: Request, settings: SettingsDep, csrf: CertField
) -> RedirectResponse:
    _check_csrf(request, csrf)
    _require_admin(request, "admin:manage_certificates")
    sync_extracted_certificates(settings)
    return RedirectResponse("/admin#certificates", status_code=status.HTTP_303_SEE_OTHER)
