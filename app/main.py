import asyncio
import functools
import hashlib
import logging
import os
import re
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import escape
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import anyio.to_thread
import httpx
import psycopg
import requests
from botocore.exceptions import BotoCoreError
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from openai import APIError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
)
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import HTTPConnection

from app import call_tally
from app.access_control import VISITOR, Principal
from app.admin import resume_update_in_progress
from app.admin import router as admin_router
from app.agent import (
    ResumeAgentContext,
    ResumeSearchUnavailable,
    build_resume_agent,
)
from app.assets import version_asset_links
from app.audit import record_audit_event
from app.certificates import (
    brand_icon_host,
    ensure_certificates_table,
    fetch_icon,
    get_certificate_icon_source,
    list_certificates,
    sync_extracted_certificates,
)
from app.chat_export import ChatExport, build_chat_pdf
from app.chat_log import (
    BLOCKED_QUESTION_PLACEHOLDER,
    ensure_chat_log_table,
    record_chat_turn,
)
from app.contact import (
    CONTACT_LIMIT_PER_SESSION,
    ContactRequest,
    ensure_contact_table,
    notify_owner_async,
    store_contact_message,
)
from app.conversation import (
    agent_question,
    decompose_question,
    english_only_response,
    is_assistant_or_site_question,
    is_contact_request,
    is_conversation_summary_request,
    is_resume_overview_request,
    is_resume_summary_request,
    is_resume_topic_query,
    personal_topic_response,
    prepare_conversational_message,
    reframe_opinion,
    split_small_talk,
    summarize_conversation,
)
from app.crawl_protection import NO_INDEX, is_direct_asset_view, robots_tag
from app.crawl_protection import robots_txt as build_robots_txt
from app.crawl_protection import should_block as should_block_crawler
from app.crawl_protection import sitemap_xml as build_sitemap_xml
from app.db_refresh import ensure_refresh_table
from app.db_refresh import start_size_watch as start_db_size_watch
from app.embeddings import (
    EmbeddingConfigurationError,
    EmbeddingResponseError,
    OpenRouterEmbeddings,
)
from app.faq import (
    FAQS,
    PROFILE_NOTE_IDS,
    RESUME_SUMMARY_FAQ,
    FAQItem,
    correct_spelling,
    find_faq,
    normalize_question,
)
from app.feedback import (
    ANSWERS,
    FeedbackError,
    clean_vote,
    ensure_feedback_table,
    record_feedback,
)
from app.feedback import MAX_COMMENT as MAX_FEEDBACK_COMMENT
from app.geoip import OPTED_OUT, locate
from app.geoip import opted_out as location_opted_out
from app.geoip import start_refresh_watch as start_ip_refresh_watch
from app.guardrails import (
    MAX_QUOTE,
    NO_LETTERS_MESSAGE,
    PROFILE_NOTE_FOOTER,
    TOOL_SOURCE_PATTERN,
    UNSUPPORTED_ANSWER,
    blocked_answer,
    citation_problem,
    detect_prompt_leakage,
    enforce_resume_citations,
    has_letters,
    is_blocked_answer,
    question_text,
    screen_user_input,
    too_long_message,
    too_short_message,
    visible_length,
    word_count,
)
from app.index_sync import ensure_index_current
from app.keep_awake import start_keep_awake
from app.key_pool import enable_persistence as enable_key_usage_persistence
from app.key_pool import flush_all as flush_key_usage
from app.link_clicks import (
    click_to_record,
    download_to_record,
    ensure_link_clicks_table,
    record_download,
    record_link_event,
)
from app.load_shedding import overload_message, overloaded, should_shed
from app.message_queue import DeadLetter, MessageBroker, QueueFullError, Record
from app.retrieval import (
    ANSWER_CACHE,
    EMBEDDINGS_RETRY_AFTER_SECONDS,
    EmbeddingsUnavailable,
    HybridRetriever,
    SemanticAnswerCache,
    embeddings_known_down,
    embeddings_recovered,
    embeddings_unavailable,
    mark_embeddings_down,
)
from app.settings import PROJECT_ROOT, Settings
from app.stop_page import not_found_page
from app.storage import (
    RESUME_DOWNLOAD_NAME,
    S3ConfigurationError,
    create_resume_download_url,
    create_resume_page_url,
    restore_resume_from_storage,
    s3_delivery_available,
    validate_resume_page,
)
from app.tracing import (
    export_tracing_environment,
    start_tracing_check,
    tracing_details,
    tracing_project,
    tracing_status,
)
from app.usage import (
    current_reset,
    daily_limit_message,
    daily_usage,
    is_daily_limit_error,
    ist_today,
    key_pool,
    mark_provider_exhausted,
    provider_exhausted,
)
from app.usage_store import UsageStore
from app.visitors import (
    VISITORS_SINCE,
    ensure_visitors_table,
    place_retry,
    record_visit,
    visit_needs_place,
    visit_to_record,
    visitor_counts,
)

export_tracing_environment()

FAQ_STEP = (
    "This is one of the frequently asked questions, so here's the verified "
    "answer straight away."
)
SOCIAL_STEP = (
    "This is a greeting or small talk, so I replied directly without "
    "searching the resume."
)
ENGLISH_ONLY_STEP = (
    "The question isn't in English. I answer in English only for now, so it "
    "wasn't sent to the agent and didn't use a question."
)
SCOPE_STEP = "This doesn't look like a question about Priyojit's resume."
DEFERRAL_STEP = (
    "This is a personal topic Priyojit prefers to discuss directly, so I "
    "pointed you to him."
)
SUMMARY_STEP = (
    "Recapped this session's conversation from its memory; nothing new was "
    "searched."
)
PROFILE_FAQ_STEP = (
    "This is one of the frequently asked questions, answered with details "
    "Priyojit shared himself."
)
PDF_ROUTES = {"/api/resume/view", "/api/resume/download"}

STATIC_DIR = PROJECT_ROOT / "static"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
# Most questions a session can get; each new session is sized from the day's
# remaining OpenRouter requests (see _session_limit), so it can be as low as 1.
_STARTUP_SETTINGS = Settings()
SESSION_CALL_LIMIT = _STARTUP_SETTINGS.session_question_limit
# Question input rules (QUESTION_MIN_CHARACTERS / _MAX_WORDS /
# _MAX_CHARACTERS).
MIN_QUESTION_CHARACTERS = _STARTUP_SETTINGS.question_min_characters
MAX_QUESTION_WORDS = _STARTUP_SETTINGS.question_max_words
MAX_QUESTION_CHARACTERS = _STARTUP_SETTINGS.question_max_characters
TOO_SHORT_MESSAGE = too_short_message(MIN_QUESTION_CHARACTERS)
TOO_LONG_MESSAGE = too_long_message(MAX_QUESTION_WORDS)
SESSION_EXPIRED_MESSAGE = (
    "Unfortunately, the number of calls for this session has expired. You "
    "can try with a new session or call Priyojit to get more details."
)
RESUME_UPDATING_MESSAGE = (
    "A new resume is being loaded and will be live within 10 minutes. Please "
    "try again shortly, or contact Priyojit directly for details."
)
OUT_OF_SCOPE_ANSWER = (
    "I can only help with questions about Priyojit's resume, experience, "
    "projects, and skills."
)
_agent_lock = threading.Lock()
_resume_agent: Any | None = None
_session_usage_lock = threading.Lock()
_session_call_counts: dict[str, int] = {}
_session_limits: dict[str, int] = {}
# Last question time per session (monotonic seconds) and recently ended
# sessions.
_session_last_seen: OrderedDict[str, float] = OrderedDict()
_ended_sessions: OrderedDict[str, None] = OrderedDict()


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARACTERS)

    @field_validator("question")
    @classmethod
    def question_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError(
                "Question must contain non-whitespace characters."
            )
        text = question_text(value)
        if visible_length(text) < MIN_QUESTION_CHARACTERS:
            raise ValueError(TOO_SHORT_MESSAGE)
        if not has_letters(text):
            raise ValueError(NO_LETTERS_MESSAGE)
        if word_count(value) > MAX_QUESTION_WORDS:
            raise ValueError(TOO_LONG_MESSAGE)
        return value


class CitationSource(BaseModel):
    # S1..S99: a multi-part question gets TOP_K + (parts - 1) passages.
    id: str = Field(pattern=r"^S[1-9]\d?$")
    page: int = Field(ge=1)
    url: str = Field(pattern=r"^/api/resume/page/[1-9]\d*$")
    # The cited resume passage, so the viewer can find and highlight it.
    quote: str = Field(default="", max_length=MAX_QUOTE)


class AgentStep(BaseModel):
    """One user-visible step of the agent's thought process (not raw
    reasoning).
    """

    stage: Literal[
        "guardrails",
        "scope",
        "plan",
        "cache",
        "search",
        "evidence",
        "draft",
        "verify",
        "usage",
    ]
    detail: str


class ChatResponse(BaseModel):
    answer: str
    sources: list[CitationSource] = Field(default_factory=list)
    cached: bool = False
    cache_type: str | None = None
    calls_remaining: int
    steps: list[AgentStep] = Field(default_factory=list)
    blocked: bool = False
    # For thumbs up/down on this answer (POST /api/feedback); empty when votes
    # are off.
    answer_id: str = ""


class FeedbackRequest(BaseModel):
    answer_id: str = Field(
        min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )
    rating: Literal["up", "down"]
    comment: str = Field(default="", max_length=MAX_FEEDBACK_COMMENT * 2)


class ChatStreamComplete(ChatResponse):
    type: Literal["complete"] = "complete"


class ChatStreamQueued(BaseModel):
    type: Literal["queued"] = "queued"
    position: int = Field(ge=0)
    partition: int = Field(ge=0)
    offset: int = Field(ge=0)


class ChatStreamToken(BaseModel):
    type: Literal["token"] = "token"
    text: str = Field(min_length=1)


_STREAM_PIECE = re.compile(r"\S+\s*")
STREAM_WORDS_PER_CHUNK = 3
STREAM_CHUNK_DELAY_SECONDS = 0.018


async def _stream_text(
    emit: Callable[[dict[str, Any]], Awaitable[None]], text: str
) -> None:
    """Send an already-known answer (stored FAQ, cache hit, refusal) as token
    events, a few words at a time, so it appears like the model's answers."""
    words = _STREAM_PIECE.findall(text)
    for start in range(0, len(words), STREAM_WORDS_PER_CHUNK):
        piece = "".join(words[start : start + STREAM_WORDS_PER_CHUNK])
        await emit(ChatStreamToken(text=piece).model_dump())
        await asyncio.sleep(STREAM_CHUNK_DELAY_SECONDS)


class SessionStatus(BaseModel):
    limit: int
    used: int
    remaining: int
    session_id: str = (
        ""  # hashed; for support and tracing, never the cookie value
    )
    idle_timeout_seconds: int = 900
    nudge_after_seconds: int = 120
    min_question_characters: int = MIN_QUESTION_CHARACTERS
    max_question_words: int = MAX_QUESTION_WORDS
    max_question_characters: int = MAX_QUESTION_CHARACTERS
    restarted: Literal["idle", "new"] | None = (
        None  # set once after a session ended
    )
    restarted_message: str | None = None
    # The day's call count (used / limit / keys) is admin-only: the admin panel
    # shows it behind admin:view_llm_usage. Visitors get availability and
    # reset.
    daily_resets_at: str = ""
    daily_resets_label: str = ""
    chatbot_available: bool = True
    unavailable_message: str | None = None


class FAQResponse(BaseModel):
    items: list[FAQItem]


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Memory: cap the worker thread pool (default 40) used for blocking work.
    anyio.to_thread.current_default_thread_limiter().total_tokens = (
        session_settings.worker_threads
    )
    # Table setup, PDF restore and index sync run in the background so the port
    # opens immediately (Render health checks); see _startup_maintenance.
    start_index_sync()
    # In the background; tracing turns itself off if LangSmith fails.
    start_tracing_check()
    # Render's free plan sleeps after 15 idle minutes: ping our own URL
    # meanwhile.
    awake = start_keep_awake(
        session_settings.keep_awake_enabled,
        session_settings.keep_awake_interval_seconds,
    )
    yield
    if awake is not None:
        awake.cancel()
    # Deploys stop the old instance: store the last few requests' counts first.
    await run_in_threadpool(flush_key_usage)


app = FastAPI(
    title="Priyojit Chakraborty | AI Engineer",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)
session_settings = Settings()
app.add_middleware(
    SessionMiddleware,
    secret_key=session_settings.session_secret or secrets.token_urlsafe(32),
    session_cookie="resume_session",
    max_age=60 * 60 * 24 * 30,
    same_site="lax",
    https_only=session_settings.session_cookie_secure,
)
# CORS: same-origin only unless CORS_ALLOWED_ORIGINS lists exact https origins.
# Even those may only *read* (GET) the public JSON API: no cookies/credentials,
# no POST (chat, contact, admin), no custom headers, nothing exposed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=session_settings.cors_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["Accept", "Content-Type"],
    expose_headers=[],
    max_age=600,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.include_router(admin_router)
logger = logging.getLogger(__name__)


def _browser_page_request(request: Request) -> bool:
    """A page opened in a browser (it asks for HTML), not an API call or a
    file.
    """
    path = request.url.path
    return (
        request.method in ("GET", "HEAD")
        and not path.startswith(("/api/", "/static/"))
        and "text/html" in request.headers.get("accept", "")
    )


@app.exception_handler(StarletteHTTPException)
async def _not_found_page(
    request: Request, exc: StarletteHTTPException
) -> Response:
    """Unknown pages opened in a browser get the "Page not found" page, which
    says the visitor isn't allowed there; API calls and files keep the JSON
    error."""
    if exc.status_code == status.HTTP_404_NOT_FOUND and _browser_page_request(
        request
    ):
        return not_found_page(get_settings().stop_page_redirect_seconds)
    return await http_exception_handler(request, exc)


def sync_resume_index(settings: Settings) -> None:
    """Rebuild the index if the resume PDF changed; never fail the caller."""
    try:
        ensure_index_current(settings)
    except Exception:
        logger.exception(
            "Resume index sync failed; continuing with the existing index."
        )


def _startup_maintenance(settings: Settings) -> None:
    # Ephemeral disks (Render): restore an admin-uploaded PDF before indexing,
    # so the image's older bundled copy is never re-indexed over it.
    restore_resume_from_storage(settings)
    try:
        # OpenRouter request counts survive restarts and deployments.
        usage_store = UsageStore(settings.database_url)
        usage_store.ensure_table()
        enable_key_usage_persistence(usage_store)
    except psycopg.Error:
        logger.exception(
            "Could not set up stored OpenRouter usage; counting in memory."
        )
    try:
        ensure_contact_table(settings.database_url)
        ensure_certificates_table(settings.database_url)
        ensure_chat_log_table(settings.database_url)
        ensure_visitors_table(settings.database_url)
        ensure_link_clicks_table(settings.database_url)
        ensure_feedback_table(settings.database_url)
        ensure_refresh_table(settings.database_url)
        # Queue certificates found in the PDF for admin review (never
        # auto-published).
        sync_extracted_certificates(settings)
    except psycopg.Error:
        logger.exception(
            "Could not create the contact/certificates/chat tables."
        )
    sync_resume_index(settings)
    # Prune old log rows once the database reaches its size limit (checked now,
    # then every few hours), and load this month's IP-to-place data when it is
    # missing or over a month old (checked now, then daily; a failure is logged
    # and shown on the admin panel, and locations stay unknown or old).
    start_db_size_watch(settings)
    start_ip_refresh_watch(settings)


def start_index_sync() -> None:
    threading.Thread(
        target=_startup_maintenance,
        args=(Settings(),),
        daemon=True,
        name="startup-maintenance",
    ).start()


@app.get("/api/certificates")
def certificates_api() -> dict[str, Any]:
    try:
        items = list_certificates(Settings())
    except psycopg.Error:
        items = []
    return {
        "items": [
            {**item.model_dump(), "icon": f"/api/certificates/{item.id}/icon"}
            for item in items
        ]
    }


@app.get("/api/certificates/{certificate_id}/icon", include_in_schema=False)
def certificate_icon(certificate_id: int) -> Response:
    # Public on purpose, no owner to check: the lookup returns only approved
    # certificates, the same ones /api/certificates lists; any other id is a
    # 404.
    settings = Settings()
    try:
        source = get_certificate_icon_source(settings, certificate_id)
    except psycopg.Error:
        source = None
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    url, name, issuer = source
    # The brand's logo (Gemini, Claude, OpenAI...), not the badge host's
    # (Credly).
    brand = brand_icon_host(name, issuer)
    if not url and not brand:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    body, content_type = fetch_icon(
        url, urlsplit(url).hostname or issuer or name, brand
    )
    return Response(
        content=body,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


class ContactResponse(BaseModel):
    status: Literal["received"] = "received"
    message: str


@app.post("/api/contact", response_model=ContactResponse)
def contact(
    request: ContactRequest,
    http_request: Request,
    settings: Annotated[Settings, Depends(lambda: get_settings())],
) -> ContactResponse:
    """Store a contact-form message for the owner (and email them)."""
    sent = int(http_request.session.get("contact_sent", 0))
    if sent >= CONTACT_LIMIT_PER_SESSION:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Thanks! You've already sent a few messages; Priyojit "
            "will be in touch.",
        )
    session_id = http_request.session.setdefault(
        "session_id", secrets.token_urlsafe(18)
    )
    try:
        message_id = store_contact_message(
            settings, request, hashlib.sha256(session_id.encode()).hexdigest()
        )
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Your message couldn't be saved right now; please email "
            "Priyojit directly.",
        ) from error
    http_request.session["contact_sent"] = sent + 1
    notify_owner_async(settings, message_id, request)
    _audit_request(http_request, settings, VISITOR, "contact_form", "stored")
    return ContactResponse(
        message="Thanks for reaching out! Your message was delivered to "
        "Priyojit."
    )


MAX_REQUEST_BYTES = 8 * 1024 * 1024  # the largest chat export is about 4 MB
UPLOAD_FORM_OVERHEAD = 64 * 1024  # multipart boundaries and the CSRF field
UPLOAD_ROUTES = frozenset({"/admin/resume"})


def _body_too_large(
    path: str, content_length: str | None
) -> tuple[str, int] | None:
    """(message, status) when a body must be refused unread, else None."""
    upload = path in UPLOAD_ROUTES
    if content_length is None or not content_length.isdigit():
        # Browsers always send a length with a form upload; a stream of unknown
        # size could be anything.
        return (
            ("A file upload needs a Content-Length.", 411) if upload else None
        )
    limit = (
        session_settings.admin_max_upload_bytes + UPLOAD_FORM_OVERHEAD
        if upload
        else MAX_REQUEST_BYTES
    )
    if int(content_length) > limit:
        return "The request is too large.", status.HTTP_413_CONTENT_TOO_LARGE
    return None


def _refusal(request: Request, path: str) -> Response | None:
    """A response that refuses the request outright, or None to go on."""
    # Anti-crawling: robots.txt is only a request, so known AI crawlers and
    # scraping clients are refused outright (robots/security.txt stay
    # readable).
    if should_block_crawler(path, request.headers.get("user-agent", "")):
        return PlainTextResponse(
            "Automated access to this site is not permitted.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    # Static assets (JS, CSS, the social banner) load inside the page only;
    # opening one in the address bar, a new tab or a frame is refused.
    if is_direct_asset_view(
        path,
        request.headers.get("sec-fetch-dest", ""),
        request.headers.get("sec-fetch-mode", ""),
    ):
        return PlainTextResponse(
            "This file is part of the website and can't be opened directly.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    # Too-large bodies are refused from Content-Length, before anything is
    # read: FastAPI would otherwise receive the whole upload before the
    # handler's own sign-in and CSRF checks run.
    if request.method in {"POST", "PUT", "PATCH"} and (
        too_large := _body_too_large(
            path, request.headers.get("content-length")
        )
    ):
        return PlainTextResponse(too_large[0], status_code=too_large[1])
    return None


def _overload_response(request: Request) -> Response | None:
    """512 MB hosts: a 429 for new expensive work before memory runs out."""
    if not (
        request.method == "POST"
        and should_shed(request.url.path)
        and overloaded(session_settings)
    ):
        return None
    retry_after = session_settings.overload_retry_after_seconds
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "detail": overload_message(session_settings),
            "code": "overloaded",
            "retry_after": retry_after,
        },
        headers={"Retry-After": str(retry_after)},
    )


def _set_common_headers(
    request: Request, response: Response, path: str
) -> None:
    """Headers every response carries, refusals included."""
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(self), geolocation=()"
    )
    response.headers["X-Robots-Tag"] = robots_tag(
        path, session_settings.allow_search_indexing
    )
    if request.url.scheme == "https":
        # Browsers then refuse plain http to this host for a year. Only over
        # https (browsers ignore it on http). Render's TLS proxy makes requests
        # look like https here; local http://localhost never gets it.
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )


def _set_page_policy(response: Response, path: str) -> None:
    """The page CSP (with COEP) and how long a browser may cache it."""
    public_origin = urlsplit(session_settings.public_base_url)
    websocket_scheme = "wss" if public_origin.scheme == "https" else "ws"
    websocket_origin = f"{websocket_scheme}://{public_origin.netloc}"
    response.headers["Cross-Origin-Embedder-Policy"] = "require-corp"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data: https://static.pepy.tech; font-src 'self'; "
        f"connect-src 'self' {websocket_origin}; "
        "form-action 'self' mailto:; base-uri 'self'; frame-ancestors 'none'; "
        "object-src 'none'"
    )
    if path.startswith(("/api/", "/admin")):
        response.headers["Cache-Control"] = "no-store"
    elif path.startswith("/static/") or path in {
        "/",
        "/privacy",
        "/resume/viewer",
    }:
        # Pages and their scripts/styles: always revalidate (cheap 304s via
        # ETag), so a deploy never leaves a browser on an old app.js. Asset
        # links also carry a content-hash ?v= (app.assets), which changes on
        # every edit.
        response.headers.setdefault("Cache-Control", "no-cache")


@app.middleware("http")
async def apply_security_headers(request: Request, call_next):
    path = request.url.path
    # Refusals still get every security header (scanners and scripts see
    # these 403s, not the pages).
    refused = _refusal(request, path)
    if refused is not None:
        _set_common_headers(request, refused, path)
        refused.headers["X-Robots-Tag"] = NO_INDEX
        refused.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'"
        )
        refused.headers["Cache-Control"] = "no-store"
        return refused
    response = _overload_response(request)
    if response is None:
        response = await call_next(request)
    _set_common_headers(request, response, path)
    if path in PDF_ROUTES:
        # The page CSP (object-src 'none') and COEP block the browser's
        # built-in PDF viewer, so the app-served PDF gets a viewer-compatible
        # policy.
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        response.headers["Cache-Control"] = "no-store"
        return response
    _set_page_policy(response, path)
    _reset_stale_visitor(request, response)
    _keep_cookies_private(response)
    return response


def _keep_cookies_private(response: Response) -> None:
    """A response that sets a cookie is never stored by a shared cache
    (Cloudflare, a proxy): ``private`` is added to its Cache-Control and
    ``public`` removed, unless it is already ``no-store`` or ``private``.
    Browsers still revalidate pages as before (``no-cache`` stays)."""
    if "set-cookie" not in response.headers:
        return
    directives = [
        directive.strip()
        for directive in response.headers.get("Cache-Control", "").split(",")
        if directive.strip()
    ]
    names = {directive.split("=")[0].lower() for directive in directives}
    if names & {"no-store", "private"}:
        return
    kept = [d for d in directives if d.lower() != "public"]
    response.headers["Cache-Control"] = ", ".join(["private", *kept])


SITE_VERSION_COOKIE = "site_version"
# Cookies this site sets; reset when a visitor returns after a new deploy.
SITE_COOKIES = ("resume_session", "admin_login_csrf")
_PAGE_PATHS = {"/", "/privacy", "/admin", "/resume/viewer"}


def site_version() -> str:
    """The deployed commit (RENDER_GIT_COMMIT on Render); empty locally."""
    return os.environ.get("RENDER_GIT_COMMIT", "")[:12]


def _reset_stale_visitor(request: Request, response: Response) -> None:
    """After a deploy, give returning visitors a clean start.

    On a page load (not API calls, which would race each other) from a browser
    whose site_version cookie is older than the deployed commit: clear its
    cookies (chat session, admin sign-in), then record the new version.
    First-time visitors only get the version cookie. Does nothing when no
    commit is known (local runs).

    No Clear-Site-Data header: Chrome (on Android especially) can stall the
    page load for a long time while it clears the cache, so returning visitors
    saw a page that never loaded while incognito worked. It isn't needed
    either: pages and static files are sent with Cache-Control: no-cache, so
    browsers already revalidate them on every load (``private`` is added
    when a cookie is set, see _keep_cookies_private).
    """
    version = site_version()
    if (
        not version
        or request.method != "GET"
        or request.url.path not in _PAGE_PATHS
        or request.cookies.get(SITE_VERSION_COOKIE) == version
    ):
        return
    if request.cookies:  # returning visitor on an older version
        already_set = " ".join(response.headers.getlist("set-cookie"))
        for name in SITE_COOKIES:
            if name in request.cookies and f"{name}=" not in already_set:
                path = "/admin" if name == "admin_login_csrf" else "/"
                response.delete_cookie(name, path=path)
    response.set_cookie(
        SITE_VERSION_COOKIE,
        version,
        max_age=60 * 60 * 24 * 365,
        httponly=True,
        samesite="lax",
        secure=session_settings.session_cookie_secure,
    )


def get_settings() -> Settings:
    return Settings()


SettingsDependency = Annotated[Settings, Depends(get_settings)]


def _get_resume_agent(
    settings: Settings, embeddings: OpenRouterEmbeddings
) -> Any:
    global _resume_agent
    if _resume_agent is None:
        with _agent_lock:
            if _resume_agent is None:
                _resume_agent = build_resume_agent(
                    settings,
                    HybridRetriever(settings, embeddings),
                )
    return _resume_agent


_active_threads: OrderedDict[str, None] = OrderedDict()
_threads_lock = threading.Lock()


def _touch_thread(agent: Any, session_id: str, limit: int) -> None:
    """Keep at most `limit` conversations in the in-memory checkpointer (LRU).

    InMemorySaver never forgets on its own; on a 512 MB host an unbounded
    thread store is a slow memory leak, so the oldest sessions are evicted.
    """
    evicted: list[str] = []
    with _threads_lock:
        _active_threads[session_id] = None
        _active_threads.move_to_end(session_id)
        while len(_active_threads) > max(limit, 1):
            oldest, _ = _active_threads.popitem(last=False)
            evicted.append(oldest)
    checkpointer = getattr(agent, "checkpointer", None)
    for thread_id in evicted:
        if checkpointer is not None and hasattr(checkpointer, "delete_thread"):
            checkpointer.delete_thread(thread_id)


def _release_session_call(session: dict[str, Any], session_id: str) -> None:
    """Give back a reserved question when the server refused to run it."""
    with _session_usage_lock:
        used = max(_session_call_counts.get(session_id, 1) - 1, 0)
        _session_call_counts[session_id] = used
        session["chat_calls_used"] = used


def _faq_answer(
    question: str,
) -> tuple[str, list[dict[str, int | str]], str] | None:
    """A stored answer for a suggested question (no model call).

    Matches the suggested questions, their listed rephrasings and patterns, and
    any "summarize the resume" style request. Resume answers cite their stored
    pages; profile notes Priyojit shared (not in the resume) carry no
    citations. Returns (answer, sources, thought-process step text).
    """
    item = find_faq(question)
    if item is None and (
        is_resume_summary_request(question)
        or is_resume_summary_request(correct_spelling(question))
    ):
        item = RESUME_SUMMARY_FAQ
    if item is None:
        return None
    if not item.from_resume:
        return item.answer, [], PROFILE_FAQ_STEP
    sources: list[dict[str, int | str]] = [
        {"id": f"S{index}", "page": page, "url": f"/api/resume/page/{page}"}
        for index, page in enumerate(item.source_pages, start=1)
    ]
    answer = item.answer
    if (
        "[S" not in answer
    ):  # answers without inline markers cite all their pages
        answer = f"{answer} " + "".join(
            f"[{source['id']}]" for source in sources
        )
    return answer, sources, FAQ_STEP


def session_trace_id(session_id: str) -> str:
    """Stable, non-reversible id for one chat session (audit log, tracing)."""
    return hashlib.sha256(session_id.encode()).hexdigest()


def _agent_config(session_id: str) -> dict[str, Any]:
    """Run config: memory per session plus trace metadata. LangSmith groups a
    conversation's runs into one thread by `session_id`; only the hashed id
    leaves the process."""
    trace_id = session_trace_id(session_id)
    metadata = {"session_id": trace_id, "thread_id": trace_id}
    for name, variable in (
        ("agent_id", "LANGSMITH_AGENT_ID"),
        ("environment", "LANGSMITH_AGENT_ENVIRONMENT"),
    ):
        if value := os.environ.get(variable, "").strip():
            metadata[name] = value
    return {
        "configurable": {"thread_id": session_id},
        "metadata": metadata,
        "tags": ["resume-chat"],
        "run_name": "resume-chat",
    }


def _agent_answer(
    agent: Any,
    question: str,
    session_id: str,
    principal: Principal,
    sub_questions: Sequence[str] = (),
    embeddings_down: bool = False,
) -> tuple[str, list[dict[str, int | str]]]:
    settings = Settings()
    _touch_thread(agent, session_id, settings.max_conversation_sessions)
    context = ResumeAgentContext(
        principal=principal,
        sub_questions=list(sub_questions),
        embeddings_down=embeddings_down,
    )
    result = _invoke_agent(agent, question, session_id, context)
    attempts = 1
    while attempts < settings.agent_max_iterations:
        revision = _revision_request(result["messages"])
        if revision is None or not model_budget_available(settings):
            break
        with call_tally.phase("revision"):
            result = _invoke_agent(agent, revision, session_id, context)
        attempts += 1
    return _extract_agent_answer(result["messages"], turns=attempts)


def _invoke_agent(
    agent: Any, content: str, session_id: str, context: ResumeAgentContext
) -> dict[str, Any]:
    """Run the agent asynchronously (agent.ainvoke on the server's event loop,
    so model calls, retries and the search tool are all async), from the REST
    path's worker thread. Outside the server (scripts) it runs synchronously.
    """
    payload = {"messages": [{"role": "user", "content": content}]}
    config = _agent_config(session_id)
    tally, phase = call_tally.snapshot()
    ainvoke = getattr(agent, "ainvoke", None)
    if ainvoke is not None and asyncio.iscoroutinefunction(ainvoke):

        async def run() -> dict[str, Any]:
            # Context variables don't cross into the loop: carry the tally
            # over.
            call_tally.restore(tally, phase)
            return await ainvoke(payload, config=config, context=context)

        try:
            return anyio.from_thread.run(run)
        except anyio.NoEventLoopError:
            pass
    return agent.invoke(payload, config=config, context=context)


def _conversation_summary(
    session_id: str,
) -> tuple[str, list[dict[str, int | str]]]:
    with _agent_lock:
        agent = _resume_agent
    if agent is None:
        return summarize_conversation([])
    state = agent.get_state({"configurable": {"thread_id": session_id}})
    return summarize_conversation(state.values.get("messages", []))


async def _async_conversation_summary(
    session_id: str,
) -> tuple[str, list[dict[str, int | str]]]:
    with _agent_lock:
        agent = _resume_agent
    if agent is None:
        return summarize_conversation([])
    state = await agent.aget_state({"configurable": {"thread_id": session_id}})
    return summarize_conversation(state.values.get("messages", []))


def _previous_user_question(messages: Sequence[Any]) -> str | None:
    for message in reversed(messages):
        if getattr(message, "type", None) == "human":
            content = getattr(message, "content", None)
            if isinstance(content, str) and content.strip():
                return content
    return None


def _session_previous_question(session_id: str) -> str | None:
    with _agent_lock:
        agent = _resume_agent
    if agent is None:
        return None
    state = agent.get_state({"configurable": {"thread_id": session_id}})
    return _previous_user_question(state.values.get("messages", []))


async def _async_session_previous_question(session_id: str) -> str | None:
    with _agent_lock:
        agent = _resume_agent
    if agent is None:
        return None
    state = await agent.aget_state({"configurable": {"thread_id": session_id}})
    return _previous_user_question(state.values.get("messages", []))


class RelevanceDecision(BaseModel):
    related: bool
    contextual: bool = False
    max_similarity: float = 0.0


# The embedding service is down, so the scope gate (embedding similarity) and
# the semantic cache can't run: the question goes to the agent, which reads the
# whole resume (all its chunks, cited as they are) and declines off-topic
# questions itself.
WHOLE_RESUME_DECISION = RelevanceDecision(related=True)
WHOLE_RESUME_STEP = (
    "The search service is down right now, so I read Priyojit's whole resume "
    "instead."
)


def query_vector_or_none(embeddings: Any, question: str) -> list[float] | None:
    """The question's embedding, or None while the embedding service is down
    (then the answer comes from the whole resume)."""
    if embeddings_known_down():  # failed recently: don't wait on it again
        return None
    try:
        vector = embeddings.embed_query(question)
    except Exception as error:
        if not embeddings_unavailable(error):
            raise
        mark_embeddings_down()
        logger.warning(
            "Embeddings unavailable (%s); answering from the whole resume "
            "and skipping the embedding service for %d s.",
            type(error).__name__,
            EMBEDDINGS_RETRY_AFTER_SECONDS,
        )
        return None
    embeddings_recovered()  # back up: drop the cached whole-resume chunks
    return vector


def _max_similarity(results: Sequence[dict[str, Any]]) -> float:
    return max(
        (float(item.get("similarity", 0.0)) for item in results), default=0.0
    )


def assess_relevance(
    retriever: HybridRetriever,
    question: str,
    query_vector: list[float],
    previous_question: str | None,
) -> RelevanceDecision:
    """Decide whether a question is about the resume before spending a model
    call.

    Follow-ups such as "Which model did he train for it?" carry no resume terms
    on their own, so when the standalone check fails and the session has a
    previous question, the check is repeated on the two questions together.
    """
    try:
        results = retriever.search(question, query_vector=query_vector)
    except EmbeddingsUnavailable:
        return WHOLE_RESUME_DECISION  # the agent decides
    similarity = _max_similarity(results)
    if (
        retriever.is_resume_related(results)
        or is_resume_overview_request(question)
        or is_contact_request(question)
        or is_resume_topic_query(question)
    ):
        return RelevanceDecision(related=True, max_similarity=similarity)
    if previous_question:
        try:
            contextual_results = retriever.search(
                f"{previous_question}\n{question}"
            )
        except EmbeddingsUnavailable:
            return WHOLE_RESUME_DECISION
        if retriever.is_resume_related(contextual_results):
            return RelevanceDecision(
                related=True,
                contextual=True,
                max_similarity=_max_similarity(contextual_results),
            )
    return RelevanceDecision(related=False, max_similarity=similarity)


def _recent_tool_results(messages: Sequence[Any], turns: int) -> list[str]:
    """Search results returned since the last `turns` user messages."""
    human = [
        index
        for index, message in enumerate(messages)
        if message.type == "human"
    ]
    start = human[-turns] + 1 if len(human) >= turns else 0
    return [
        message.content
        for message in messages[start:]
        if message.type == "tool" and isinstance(message.content, str)
    ]


def _ai_text(message: Any) -> str | None:
    """The text of an AI message (plain or text blocks), else None."""
    content = getattr(message, "content", None)
    if getattr(message, "type", None) != "ai" or not content:
        return None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return None


def _latest_turn(
    messages: Sequence[Any], turns: int = 1
) -> tuple[str | None, list[str]]:
    """The last AI answer text and the search results of the last `turns` user
    turns (a revision turn may reuse the first turn's search)."""
    tool_results = _recent_tool_results(messages, turns)
    for message in reversed(messages):
        text = _ai_text(message)
        if text is not None:
            return text, tool_results
    return None, tool_results


def _extract_agent_answer(
    messages: Sequence[Any], turns: int = 1
) -> tuple[str, list[dict[str, int | str]]]:
    answer, tool_results = _latest_turn(messages, turns)
    if answer is None:
        return UNSUPPORTED_ANSWER, []
    return enforce_resume_citations(answer, tool_results, PROFILE_NOTE_IDS)


def _revision_request(messages: Sequence[Any]) -> str | None:
    """When the draft would fail verification, the message asking the agent to
    fix it (one retry), else None."""
    answer, tool_results = _latest_turn(messages)
    if answer is None or detect_prompt_leakage(answer):
        return None
    if (
        enforce_resume_citations(answer, tool_results, PROFILE_NOTE_IDS)[0]
        != UNSUPPORTED_ANSWER
    ):
        return None
    problem = (
        citation_problem(answer, tool_results)
        or "The citations could not be matched."
    )
    return (
        "Your previous reply could not be verified against the resume, so "
        f"it was not shown. Problem: {problem} Rewrite the reply for the "
        "same question. Call search_resume if you have not searched yet, "
        "put one marker per bracket after each claim (for example [S1][S2], "
        "never [S1, S2]), and use only markers from the search results. If "
        "the resume does not cover the question, say so in one sentence, "
        "add one cited sentence about the closest thing the resume does "
        "cover, and suggest a related question."
    )


REVISION_STEP = (
    "First draft wasn't fully backed by the resume, so the agent is revising "
    "it."
)


def _new_session_allowance(settings: Settings) -> int:
    """Questions a new session gets: up to the cap, fewer when the day is
    nearly spent.
    """
    daily = daily_usage(settings)
    per_question = max(1, settings.openrouter_requests_per_question)
    return max(
        1,
        min(settings.session_question_limit, daily.remaining // per_question),
    )


SESSION_TRACKING_MAX = 10_000


def _session_idle_message(settings: Settings) -> str:
    minutes = max(1, round(settings.session_idle_timeout_seconds / 60))
    return (
        f"This chat session ended after {minutes} minutes of inactivity. A "
        "new session has started, so the earlier conversation context is "
        "gone. Please ask again."
    )


def _end_session(session_id: str) -> None:
    """Forget a session: its question count, allowance and chat memory."""
    with _session_usage_lock:
        _session_call_counts.pop(session_id, None)
        _session_limits.pop(session_id, None)
        _session_last_seen.pop(session_id, None)
        _ended_sessions[session_id] = None
        while len(_ended_sessions) > SESSION_TRACKING_MAX:
            _ended_sessions.popitem(last=False)
    with _threads_lock:
        _active_threads.pop(session_id, None)
    with _agent_lock:
        agent = _resume_agent
    checkpointer = getattr(agent, "checkpointer", None)
    if checkpointer is not None and hasattr(checkpointer, "delete_thread"):
        checkpointer.delete_thread(session_id)


def _session_expired(session: dict[str, Any]) -> bool:
    """Ended, or idle longer than SESSION_IDLE_TIMEOUT_SECONDS since its last
    question.
    """
    session_id = session.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return False
    with _session_usage_lock:
        if session_id in _ended_sessions:
            return True
        last_seen = _session_last_seen.get(session_id)
    timeout = get_settings().session_idle_timeout_seconds
    if last_seen is not None and time.monotonic() - last_seen > timeout:
        _end_session(session_id)
        return True
    return False


def _session_id(session: dict[str, Any]) -> str:
    """This visitor's session id; a new one replaces an ended or idle one."""
    if _session_expired(session):
        session.pop("session_id", None)
        session.pop("chat_calls_used", None)
        session.pop("chat_call_limit", None)
        session["session_restarted"] = "idle"
    # At the daily refill (5:30 AM IST) every visitor starts a fresh session:
    # 0/10.
    day = current_reset().isoformat()
    if session.get("chat_day") != day:
        session.pop("session_id", None)
        session.pop("chat_calls_used", None)
        session.pop("chat_call_limit", None)
        session["chat_day"] = day
    return session.setdefault("session_id", secrets.token_urlsafe(18))


def _touch_session(session_id: str) -> None:
    with _session_usage_lock:
        _session_last_seen[session_id] = time.monotonic()
        _session_last_seen.move_to_end(session_id)
        while len(_session_last_seen) > SESSION_TRACKING_MAX:
            _session_last_seen.popitem(last=False)


def _session_limit(session: dict[str, Any]) -> int:
    """This session's question allowance, fixed when the session starts."""
    session_id = _session_id(session)
    with _session_usage_lock:
        limit = _session_limits.get(session_id)
    if limit is None:
        stored = session.get("chat_call_limit")
        limit = stored if isinstance(stored, int) and stored >= 1 else None
    if limit is None:
        limit = _new_session_allowance(get_settings())
    limit = min(limit, SESSION_CALL_LIMIT)
    with _session_usage_lock:
        limit = _session_limits.setdefault(session_id, limit)
    session["chat_call_limit"] = limit
    return limit


def _session_usage(session: dict[str, Any]) -> tuple[str, int]:
    session_id = _session_id(session)
    limit = _session_limit(session)
    with _session_usage_lock:
        used = _session_call_counts.get(
            session_id,
            min(int(session.get("chat_calls_used", 0)), limit),
        )
        _session_call_counts[session_id] = used
    return session_id, used


def _reserve_session_call(session: dict[str, Any]) -> tuple[str, int] | None:
    session_id = _session_id(session)
    _touch_session(session_id)
    limit = _session_limit(session)
    with _session_usage_lock:
        used = _session_call_counts.get(
            session_id,
            min(int(session.get("chat_calls_used", 0)), limit),
        )
        if used >= limit:
            return None
        used += 1
        _session_call_counts[session_id] = used
        session["chat_calls_used"] = used
    return session_id, used


def _origin_key(url: str) -> tuple[str, str]:
    parts = urlsplit(url.strip())
    return parts.scheme.casefold(), parts.netloc.casefold()


def _same_origin_websocket(websocket: WebSocket, settings: Settings) -> bool:
    """Only this site's own pages may open the chat socket.

    The Origin must exactly match PUBLIC_BASE_URL (or an origin listed in
    WEBSOCKET_ALLOWED_ORIGINS); the Host header is not trusted. Browsers also
    send Sec-Fetch-Site, which must say same-origin when present.
    """
    origin = websocket.headers.get("origin", "")
    if not origin or urlsplit(origin).path not in {"", "/"}:
        return False
    fetch_site = websocket.headers.get("sec-fetch-site")
    if fetch_site is not None and fetch_site != "same-origin":
        return False
    allowed = {_origin_key(settings.public_base_url)} | {
        _origin_key(item) for item in settings.websocket_allowed_origins
    }
    return _origin_key(origin) in allowed


def _audit_request(
    request: HTTPConnection,
    settings: Settings,
    principal: Principal,
    action: str,
    outcome: str,
    details: dict[str, Any] | None = None,
) -> None:
    session_id = request.session.setdefault(
        "session_id", secrets.token_urlsafe(18)
    )
    try:
        record_audit_event(
            settings, principal, session_id, action, outcome, details
        )
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Audit logging is unavailable; the request was not "
            "completed.",
        ) from error


@functools.lru_cache(maxsize=4)
def _render_home(
    public_base_url: str, modified_ns: int, google_verification: str = ""
) -> str:
    """index.html with the canonical/Open Graph/JSON-LD base URL filled in, and
    Google Search Console's verification tag when GOOGLE_SITE_VERIFICATION is
    set."""
    html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace(
        "__PUBLIC_BASE_URL__", escape(public_base_url.rstrip("/"))
    )
    verification = (
        '<meta name="google-site-verification" '
        f'content="{escape(google_verification)}">'
        if google_verification
        else ""
    )
    html = html.replace("<!-- __GOOGLE_SITE_VERIFICATION__ -->", verification)
    return version_asset_links(html)


@app.get("/", include_in_schema=False)
def home() -> Response:
    if resume_update_in_progress():
        return FileResponse(
            TEMPLATES_DIR / "updating.html",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers={"Retry-After": "600"},
        )
    page = TEMPLATES_DIR / "index.html"
    return HTMLResponse(
        _render_home(
            session_settings.public_base_url,
            page.stat().st_mtime_ns,
            session_settings.google_site_verification,
        )
    )


@app.get("/api/visitors")
def visitors(settings: SettingsDependency) -> JSONResponse:
    """Distinct visitors so far, for Tilly the visitor counter in the agent
    family.
    """
    try:
        counts = visitor_counts(settings.database_url, ist_today())
    except psycopg.Error:
        return JSONResponse(
            {"available": False, "total": None, "since": VISITORS_SINCE},
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        {"available": True, "total": counts.total, "since": VISITORS_SINCE},
        headers={"Cache-Control": "public, max-age=60"},
    )


@app.get("/privacy", include_in_schema=False)
def privacy_page() -> FileResponse:
    return FileResponse(TEMPLATES_DIR / "privacy.html")


@app.get("/api/health")
def health() -> dict[str, Any]:
    # Render sets RENDER_GIT_COMMIT on every deploy; the CD workflow polls this
    # to confirm the new commit is the one serving traffic.
    commit = site_version()
    body = {"status": "ok", "commit": commit} if commit else {"status": "ok"}
    # LangSmith: on / off (key rejected or unreachable) / checking / not
    # configured, and which project the traces go to. Never the key.
    body["tracing"] = tracing_status()
    if body["tracing"] != "not configured":
        body["tracing_project"] = tracing_project()
        # The LangSmith client's own view, and upload failures (short reason
        # only).
        body.update(tracing_details())
    return body


@app.get("/api/faqs", response_model=FAQResponse)
def faqs() -> FAQResponse:
    return FAQResponse(items=list(FAQS))


@app.get(
    "/robots.txt", response_class=PlainTextResponse, include_in_schema=False
)
def robots_txt(settings: SettingsDependency) -> PlainTextResponse:
    return PlainTextResponse(
        build_robots_txt(
            settings.public_base_url, settings.allow_search_indexing
        ),
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get(
    "/google{code}.html",
    response_class=PlainTextResponse,
    include_in_schema=False,
)
def google_verification_file(
    code: str, settings: SettingsDependency
) -> PlainTextResponse:
    """Google Search Console's HTML-file verification
    (GOOGLE_SITE_VERIFICATION_FILE).
    """
    name = f"google{code}.html"
    if (
        not settings.google_site_verification_file
        or name != settings.google_site_verification_file
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return PlainTextResponse(f"google-site-verification: {name}")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml(settings: SettingsDependency) -> Response:
    # Lists the home page only (never the API, PDF or admin); empty when
    # ALLOW_SEARCH_INDEXING=false. lastmod follows the resume PDF (today if it
    # hasn't been restored from storage yet: the PDF isn't in the image).
    pdf = settings.resume_pdf_path
    lastmod = (
        datetime.fromtimestamp(pdf.stat().st_mtime, UTC)
        if pdf.is_file()
        else datetime.now(UTC)
    )
    return Response(
        content=build_sitemap_xml(
            settings.public_base_url,
            settings.allow_search_indexing,
            lastmod.strftime("%Y-%m-%d"),
        ),
        media_type="application/xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get(
    "/.well-known/security.txt",
    response_class=PlainTextResponse,
    include_in_schema=False,
)
def security_txt(settings: SettingsDependency) -> str:
    """RFC 9116 security contact."""
    expires = (datetime.now(UTC) + timedelta(days=365)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    base = settings.public_base_url.rstrip("/")
    return (
        "# Please report security issues privately; do not test against\n"
        "# other visitors' data or run automated scanners or crawlers.\n"
        "Contact: mailto:chakrabortypriyojit@gmail.com\n"
        f"Expires: {expires}\n"
        "Preferred-Languages: en\n"
        f"Canonical: {base}/.well-known/security.txt\n"
    )


@app.get("/security.txt", include_in_schema=False)
def legacy_security_txt() -> RedirectResponse:
    return RedirectResponse(
        "/.well-known/security.txt",
        status_code=status.HTTP_301_MOVED_PERMANENTLY,
    )


def _record_visit_with_place(
    settings: Settings,
    digest: str,
    today: date,
    address: str | None,
    withheld: bool = False,
    retry: bool = False,
) -> None:
    # A retry (a reload already counted today) only fills in a missing place.
    if retry and not visit_needs_place(settings.database_url, digest, today):
        return
    place = OPTED_OUT if withheld else locate(address, settings.database_url)
    record_visit(settings.database_url, digest, today, place)


def _count_visit(
    request: Request,
    settings: Settings,
    background_tasks: BackgroundTasks | None,
) -> None:
    """Tilly, the visitor counter: the page calls /api/session on load, so
    only browsers that run the page are counted (one row per browser per IST
    day, app.visitors), written after the reply so the database never slows
    it down."""
    today = ist_today()
    user_agent = request.headers.get("user-agent", "")
    digest = visit_to_record(request.session, user_agent, today)
    if background_tasks is None:  # called by session_end: nothing to store
        return
    retry = None
    if digest is None:
        # Already counted today: a reload may still fill in a place that was
        # missing (IP data not loaded yet), a few times a day at most.
        retry = place_retry(
            request.session, user_agent, today, settings.visitor_place_retries
        )
    if not (digest or retry):
        return
    # The place (country, state, city) is looked up offline and only it is
    # stored; the address goes no further than this task (app.geoip). With
    # Global Privacy Control or Do Not Track on, there is no lookup at all.
    withheld = location_opted_out(request.headers)
    address = None if withheld or not request.client else request.client.host
    background_tasks.add_task(
        _record_visit_with_place,
        settings,
        digest or retry,
        today,
        address,
        withheld,
        retry is not None,
    )


def _session_allowance(
    request: Request, available: bool
) -> tuple[str, int, int]:
    """(session id, questions used, question limit) for this session."""
    if available:
        session_id, used = _session_usage(request.session)
        return session_id, used, _session_limit(request.session)
    # No calls left today: no allowance to show (never "0/10"), and none
    # fixed yet, so the session gets the full allowance after the 5:30 AM IST
    # refill.
    return _session_id(request.session), 0, 0


@app.get("/api/session", response_model=SessionStatus)
def session_status(
    request: Request,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> SessionStatus:
    settings = get_settings()
    _count_visit(request, settings, background_tasks)
    daily = daily_usage(settings)
    session_id, used, limit = _session_allowance(request, daily.available)
    restarted = request.session.pop("session_restarted", None)
    return SessionStatus(
        limit=limit,
        used=used,
        remaining=max(0, limit - used),
        session_id=session_trace_id(session_id)[:16],
        idle_timeout_seconds=settings.session_idle_timeout_seconds,
        nudge_after_seconds=settings.chat_nudge_seconds,
        restarted="idle" if restarted == "idle" else None,
        restarted_message=_session_idle_message(settings)
        if restarted == "idle"
        else None,
        chatbot_available=daily.available,
        unavailable_message=None if daily.available else daily_limit_message(),
        daily_resets_at=daily.resets_at,
        daily_resets_label=daily.resets_at_label,
    )


NEW_SESSION_MESSAGE = (
    "A new session has started with a fresh context, so the earlier "
    "conversation is gone. Ask away!"
)


@app.post("/api/session/end", response_model=SessionStatus)
def end_session(
    request: Request,
    reason: Annotated[Literal["idle", "new"], Query()] = "idle",
) -> SessionStatus:
    """End this session (idle, or the visitor asked for a new one): drop its
    context and start a fresh one with a new question allowance."""
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Same-origin only."
        )
    session_id = request.session.get("session_id")
    if isinstance(session_id, str) and session_id:
        _end_session(session_id)
    result = session_status(request)
    if reason == "new":
        result.restarted = "new"
        result.restarted_message = NEW_SESSION_MESSAGE
    return result


@app.post(
    "/api/clicks",
    status_code=status.HTTP_204_NO_CONTENT,
    include_in_schema=False,
)
def record_click(
    request: Request,
    background_tasks: BackgroundTasks,
    target: Annotated[str, Query(max_length=20)],
    place: Annotated[str, Query(max_length=20)] = "page",
) -> Response:
    """A click on Priyojit's LinkedIn, GitHub, email or phone link, for the
    admin panel (app.link_clicks): once per browser, link and day; nothing
    about the visitor."""
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Same-origin only."
        )
    today = ist_today()
    counted = click_to_record(
        request.session,
        target,
        place,
        request.headers.get("user-agent", ""),
        today,
    )
    if counted:
        background_tasks.add_task(
            record_link_event,
            get_settings().database_url,
            counted[0],
            counted[1],
            today,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/api/chat/export", include_in_schema=False)
def export_chat(request: Request, export: ChatExport) -> Response:
    """The visitor's chat as a PDF (header with Priyojit's details, footer with
    page numbers). Built from the transcript the page sends; nothing is stored.
    """
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Same-origin only."
        )
    settings = get_settings()
    pdf = build_chat_pdf(export, settings.public_base_url)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                "attachment; filename="
                '"Priyojit-Chakraborty-chat-'
                f'{export.local_time():%Y-%m-%d_%H-%M}.pdf"'
            ),
            "Cache-Control": "no-store",
        },
    )


def _local_resume_pdf(settings: Settings, disposition: str) -> FileResponse:
    if not settings.resume_pdf_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Resume PDF is temporarily unavailable.",
        )
    return FileResponse(
        settings.resume_pdf_path,
        media_type="application/pdf",
        filename=RESUME_DOWNLOAD_NAME,
        content_disposition_type=disposition,
    )


@app.get("/api/resume/download", include_in_schema=False)
def download_resume(
    request: Request,
    settings: SettingsDependency,
    background_tasks: BackgroundTasks,
    source: Annotated[str | None, Query(alias="from")] = None,
) -> Response:
    # Counted for the admin panel (app.link_clicks): which link or site it came
    # from, never who downloaded it; written after the reply, best effort.
    counted = download_to_record(
        source,
        request.headers.get("referer"),
        request.url.hostname or "",
        request.headers.get("user-agent", ""),
    )
    if counted:
        background_tasks.add_task(
            record_download, settings.database_url, counted, ist_today()
        )
    if s3_delivery_available(settings):
        try:
            url = create_resume_download_url(settings)
        except (S3ConfigurationError, BotoCoreError) as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Resume download is temporarily unavailable; check "
                "the S3 configuration.",
            ) from error
        _audit_request(
            request,
            settings,
            VISITOR,
            "resume_download",
            "presigned_url_created",
        )
        return RedirectResponse(
            url, status_code=status.HTTP_307_TEMPORARY_REDIRECT
        )
    _audit_request(
        request, settings, VISITOR, "resume_download", "served_by_app"
    )
    return _local_resume_pdf(settings, "attachment")


@app.get("/api/resume/view", include_in_schema=False)
def view_resume(settings: SettingsDependency) -> FileResponse:
    return _local_resume_pdf(settings, "inline")


@app.get("/api/resume/page/{page}", include_in_schema=False)
def resume_page(
    page: int,
    request: Request,
    settings: SettingsDependency,
) -> RedirectResponse:
    try:
        validate_resume_page(settings, page)
    except (ValueError, FileNotFoundError) as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resume page not found.",
        ) from error
    # Redirect targets are built only from constants and a validated integer:
    # this app's own PDF route, or the presigned URL for its own bucket.
    page_number = int(page)
    if not s3_delivery_available(settings):
        _audit_request(
            request,
            settings,
            VISITOR,
            "resume_citation",
            "served_by_app",
            {"page": page_number},
        )
        return RedirectResponse(
            app.url_path_for("view_resume") + f"#page={page_number:d}",
            status_code=307,
        )
    try:
        url = create_resume_page_url(settings, page_number)
    except (S3ConfigurationError, BotoCoreError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Resume citation is temporarily unavailable; check the "
            "S3 configuration.",
        ) from error
    _audit_request(
        request,
        settings,
        VISITOR,
        "resume_citation",
        "presigned_url_created",
        {"page": page_number},
    )
    return RedirectResponse(f"{url}#page={page_number:d}", status_code=307)


@functools.lru_cache(maxsize=4)
def _render_viewer(modified_ns: int) -> str:
    del modified_ns  # cache key only
    html = (TEMPLATES_DIR / "viewer.html").read_text(encoding="utf-8")
    return version_asset_links(html)


@app.get("/resume/viewer", include_in_schema=False)
def resume_viewer(
    request: Request,
    settings: SettingsDependency,
    page: Annotated[int, Query(ge=1, le=999)] = 1,
) -> HTMLResponse:
    """In-site PDF viewer (PDF.js): opens the cited page and highlights the
    cited text (?q=), found with fuzzy matching in the browser. The text to
    highlight is read only by the page's script, never put into the HTML."""
    try:
        validate_resume_page(settings, page)
    except (ValueError, FileNotFoundError) as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resume page not found.",
        ) from error
    _audit_request(
        request,
        settings,
        VISITOR,
        "resume_citation",
        "viewer_opened",
        {"page": int(page)},
    )
    template = TEMPLATES_DIR / "viewer.html"
    return HTMLResponse(_render_viewer(template.stat().st_mtime_ns))


def _chat_outcome(answer: str, cache_type: str | None) -> str:
    if is_blocked_answer(answer):
        return "blocked"
    if answer == OUT_OF_SCOPE_ANSWER:
        return "out_of_scope"
    if cache_type:
        return f"cached:{cache_type}"
    if answer == UNSUPPORTED_ANSWER:
        return "unsupported"
    return "answered"


def _record_chat_turn(
    settings: Settings,
    session_id: str | None,
    raw_question: str,
    answer: str,
    sources: list[dict[str, Any]] | None,
    cache_type: str | None,
) -> None:
    """Store a completed turn for the admin chat history (redacted question
    only).
    """
    if not session_id or settings.chat_log_max_conversations <= 0:
        return
    screened = screen_user_input(raw_question)
    question = (
        BLOCKED_QUESTION_PLACEHOLDER if screened.blocked else screened.text
    )
    record_chat_turn(
        settings.database_url,
        hashlib.sha256(session_id.encode()).hexdigest(),
        question,
        answer,
        _chat_outcome(answer, cache_type),
        sources,
        settings.chat_log_max_conversations,
    )


def _remember_answer(
    settings: Settings,
    session_id: str | None,
    raw_question: str,
    answer: str,
    cache_type: str | None,
) -> str:
    """An answer_id the visitor can vote on (app.feedback), or "" if votes are
    off.

    Keeps the question exactly as typed (before redaction and before any block)
    and as redacted, so a thumbs down on a blocked question shows the admin
    what was blocked."""
    if not session_id or settings.feedback_max_rows <= 0:
        return ""
    screened = screen_user_input(raw_question)
    return ANSWERS.remember(
        hashlib.sha256(session_id.encode()).hexdigest(),
        raw_question,
        screened.text,
        answer,
        _chat_outcome(answer, cache_type),
        blocked=screened.blocked,
        block_reasons=screened.reasons,
    )


@app.post(
    "/api/feedback",
    status_code=status.HTTP_204_NO_CONTENT,
    include_in_schema=False,
)
def answer_feedback(
    request: Request,
    feedback: FeedbackRequest,
    background_tasks: BackgroundTasks,
) -> Response:
    """Thumbs up or down on one of this session's answers (a thumbs down needs
    a reason).
    """
    if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Same-origin only."
        )
    session_id = request.session.get("session_id")
    turn = (
        ANSWERS.get(
            feedback.answer_id, hashlib.sha256(session_id.encode()).hexdigest()
        )
        if isinstance(session_id, str) and session_id
        else None
    )
    if turn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This answer can no longer be rated. Please ask again.",
        )
    try:
        rating, comment = clean_vote(feedback.rating, feedback.comment)
    except FeedbackError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    settings = get_settings()
    background_tasks.add_task(
        record_feedback,
        settings.database_url,
        feedback.answer_id,
        turn,
        rating,
        comment,
        settings.feedback_max_rows,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/api/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    http_request: Request,
    settings: SettingsDependency,
) -> ChatResponse:
    response = _answer_chat(request, http_request, settings)
    response.answer_id = _remember_answer(
        settings,
        http_request.session.get("session_id"),
        request.question,
        response.answer,
        response.cache_type,
    )
    _record_chat_turn(
        settings,
        http_request.session.get("session_id"),
        request.question,
        response.answer,
        [source.model_dump() for source in response.sources],
        response.cache_type,
    )
    return response


def _answer_chat(
    request: ChatRequest,
    http_request: Request,
    settings: Settings,
) -> ChatResponse:
    principal = VISITOR

    def audit(outcome: str, details: dict[str, Any] | None = None) -> None:
        _audit_request(
            http_request, settings, principal, "resume_chat", outcome, details
        )

    _require_chat_open(settings)
    session_id, calls_remaining = _reserve_chat_call(http_request, audit)
    response, safe_question, answer_prefix = _answer_chat_without_agent(
        request.question, http_request, session_id, calls_remaining, audit
    )
    if response is not None:
        return response
    _require_model_configured(settings, audit)
    return _agent_chat_response(
        http_request,
        settings,
        principal,
        session_id,
        safe_question,
        answer_prefix,
        calls_remaining,
        audit,
    )


def _require_chat_open(settings: Settings) -> None:
    """503 while the resume is re-indexed; 429 once the day's calls are spent
    (our count or the provider's): not one more question."""
    if resume_update_in_progress():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=RESUME_UPDATING_MESSAGE,
        )
    if provider_exhausted() or not daily_usage(settings).available:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=daily_limit_message(),
        )


def _reserve_chat_call(http_request: Request, audit: Any) -> tuple[str, int]:
    """(session id, questions left) after reserving this question, or 429."""
    reservation = _reserve_session_call(http_request.session)
    if reservation is None:
        _session_usage(http_request.session)
        audit(
            "session_quota_exceeded",
            {"limit": _session_limit(http_request.session)},
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=SESSION_EXPIRED_MESSAGE,
        )
    session_id, calls_used = reservation
    return session_id, _session_limit(http_request.session) - calls_used


def _answer_chat_without_agent(
    question: str,
    http_request: Request,
    session_id: str,
    calls_remaining: int,
    audit: Any,
) -> tuple[ChatResponse | None, str, str]:
    """Replies that need no model: refusals, other languages and small talk,
    then stored answers (_stored_chat_answer).

    Returns (response, question, answer prefix); the response is None when the
    agent has to answer the (possibly reframed) question."""
    screened = screen_user_input(question)
    if screened.blocked:
        # Refusals never reach the model, so they don't use a question.
        _release_session_call(http_request.session, session_id)
        calls_remaining += 1
        audit(
            "guardrail_blocked",
            {
                "reasons": list(screened.reasons),
                "calls_remaining": calls_remaining,
            },
        )
        return (
            ChatResponse(
                answer=blocked_answer(screened.reasons),
                calls_remaining=calls_remaining,
                steps=[
                    AgentStep(
                        stage="guardrails",
                        detail=_blocked_detail(screened.reasons),
                    )
                ],
                blocked=True,
            ),
            "",
            "",
        )
    if (english_only := english_only_response(screened.text)) is not None:
        # English only for now: answered before the agent, so it's free too.
        _release_session_call(http_request.session, session_id)
        calls_remaining += 1
        audit("not_english", {"calls_remaining": calls_remaining})
        return (
            ChatResponse(
                answer=english_only,
                calls_remaining=calls_remaining,
                steps=[
                    AgentStep(stage="guardrails", detail=ENGLISH_ONLY_STEP)
                ],
            ),
            "",
            "",
        )
    safe_question, social_response = prepare_conversational_message(
        screened.text
    )
    if social_response is not None:
        audit("social_response", {"calls_remaining": calls_remaining})
        return (
            ChatResponse(
                answer=social_response,
                cached=True,
                cache_type="social",
                calls_remaining=calls_remaining,
            ),
            "",
            "",
        )
    answer_prefix, safe_question = split_small_talk(safe_question)
    if (opinion := reframe_opinion(safe_question)) is not None:
        # "Is he the best?": no ranking, but the evidence from the resume.
        answer_prefix = " ".join(filter(None, (answer_prefix, opinion[0])))
        safe_question = opinion[1]
    stored = _stored_chat_answer(
        safe_question, http_request, session_id, calls_remaining, audit
    )
    return stored, safe_question, answer_prefix


def _stored_chat_answer(
    safe_question: str,
    http_request: Request,
    session_id: str,
    calls_remaining: int,
    audit: Any,
) -> ChatResponse | None:
    """An assistant/site refusal, a personal-topic deferral, a stored FAQ
    answer or a conversation summary.
    """
    if is_assistant_or_site_question(safe_question):
        audit(
            "out_of_scope_refused",
            {
                "calls_remaining": calls_remaining,
                "reason": "assistant_or_site",
            },
        )
        return ChatResponse(
            answer=OUT_OF_SCOPE_ANSWER, calls_remaining=calls_remaining
        )
    deferral = personal_topic_response(safe_question)
    if deferral is not None:
        audit("personal_topic_deferred", {"calls_remaining": calls_remaining})
        return ChatResponse(
            answer=deferral,
            cached=True,
            cache_type="deferral",
            calls_remaining=calls_remaining,
        )
    faq = _faq_answer(safe_question)
    if faq is not None:
        # Stored answer: no model call, so the visitor keeps this question.
        _release_session_call(http_request.session, session_id)
        audit("faq_answered")
        return ChatResponse(
            answer=faq[0],
            sources=faq[1],
            cached=True,
            cache_type="faq",
            calls_remaining=calls_remaining + 1,
            steps=[AgentStep(stage="cache", detail=faq[2])],
        )
    if is_conversation_summary_request(safe_question):
        answer, sources = _conversation_summary(session_id)
        audit(
            "conversation_summarized",
            {"source_count": len(sources), "calls_remaining": calls_remaining},
        )
        return ChatResponse(
            answer=answer,
            sources=sources,
            cached=True,
            cache_type="summary",
            calls_remaining=calls_remaining,
        )
    return None


def _require_model_configured(settings: Settings, audit: Any) -> None:
    missing = [] if settings.openrouter_api_keys else ["OPENROUTER_API_KEY_1"]
    if missing:
        audit("model_not_configured", {"missing_settings": missing})
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Chat is not configured. Set: {', '.join(missing)}.",
        )


def _chat_service_error(
    error: Exception, http_request: Request, session_id: str, audit: Any
) -> HTTPException:
    """The HTTP error for a service, tool or agent failure (the question is
    free).
    """
    if not isinstance(error, SERVICE_ERRORS):
        logger.exception("The agent failed while answering.")
    message, code = _service_error(error)
    audit(code, {"error_type": type(error).__name__})
    _release_session_call(http_request.session, session_id)  # no answer: free
    headers = {"X-Error-Code": code}
    if code in ERROR_RETRY_SECONDS:
        headers["Retry-After"] = str(ERROR_RETRY_SECONDS[code])
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS
        if code in {"model_busy", "daily_limit"}
        else status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=message,
        headers=headers,
    )


def _agent_chat_response(
    http_request: Request,
    settings: Settings,
    principal: Principal,
    session_id: str,
    safe_question: str,
    answer_prefix: str,
    calls_remaining: int,
    audit: Any,
) -> ChatResponse:
    """Relevance gate, semantic cache, then the agent; failures become HTTP
    errors.
    """
    try:
        return _answer_with_agent(
            http_request,
            settings,
            principal,
            session_id,
            safe_question,
            answer_prefix,
            calls_remaining,
        )
    except HTTPException:
        raise
    except EmbeddingConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    except Exception as error:  # service, tool or agent failure
        raise _chat_service_error(
            error, http_request, session_id, audit
        ) from error


def _answer_with_agent(
    http_request: Request,
    settings: Settings,
    principal: Principal,
    session_id: str,
    safe_question: str,
    answer_prefix: str,
    calls_remaining: int,
) -> ChatResponse:
    """The steps of _agent_chat_response; errors propagate to it."""
    embeddings = OpenRouterEmbeddings(
        key_pool=key_pool(settings),
        model=settings.embedding_model,
        site_url=settings.public_base_url,
        site_name="Priyojit Chakraborty Resume",
        dimension=settings.embedding_dimension,
        max_retries=settings.embedding_max_retries,
    )
    sync_resume_index(settings)
    query_vector = query_vector_or_none(embeddings, safe_question)
    embeddings_down = query_vector is None
    retriever = HybridRetriever(settings, embeddings)
    decision = (
        WHOLE_RESUME_DECISION
        if query_vector is None
        else assess_relevance(
            retriever,
            safe_question,
            query_vector,
            _session_previous_question(session_id),
        )
    )
    if not decision.related:
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "out_of_scope_refused",
            {
                "calls_remaining": calls_remaining,
                "max_similarity": round(decision.max_similarity, 4),
            },
        )
        return ChatResponse(
            answer=OUT_OF_SCOPE_ANSWER,
            calls_remaining=calls_remaining,
        )

    cache = SemanticAnswerCache(settings)
    cache_hit = (
        None
        if decision.contextual or query_vector is None
        else cache.lookup(query_vector)
    )
    if cache_hit is not None:
        cached_answer, cached_sources = cache_hit
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "semantic_cache_hit",
            {"calls_remaining": calls_remaining},
        )
        return ChatResponse(
            answer=cached_answer,
            sources=cached_sources,
            cached=True,
            cache_type="semantic",
            calls_remaining=calls_remaining,
        )

    if not model_budget_available(settings):
        mark_provider_exhausted()
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "daily_model_limit_exceeded",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=daily_limit_message(),
        )

    agent = _get_resume_agent(settings, embeddings)
    sub_questions = decompose_question(safe_question)
    answer, sources = _agent_answer(
        agent,
        agent_question(safe_question),
        session_id,
        principal,
        sub_questions if len(sub_questions) > 1 else (),
        embeddings_down=embeddings_down,
    )
    if sources and not decision.contextual and query_vector is not None:
        cache.store(safe_question, answer, query_vector, sources)
    if answer_prefix:
        answer = f"{answer_prefix}\n\n{answer}"
    _audit_request(
        http_request,
        settings,
        principal,
        "resume_chat",
        "agent_answered",
        {
            "source_count": len(sources),
            "calls_remaining": calls_remaining,
            "max_similarity": round(decision.max_similarity, 4),
            "contextual": decision.contextual,
            "unsupported": answer == UNSUPPORTED_ANSWER,
        },
    )
    return ChatResponse(
        answer=answer, sources=sources, calls_remaining=calls_remaining
    )


async def _close_idle_websocket(
    websocket: WebSocket, settings: Settings
) -> None:
    await websocket.send_json(
        {
            "type": "error",
            "code": "session_idle",
            "session_ended": True,
            "message": _session_idle_message(settings),
        }
    )
    await websocket.close(code=4408, reason="Session ended after inactivity.")


@app.websocket("/api/chat/stream")
async def chat_stream(websocket: WebSocket) -> None:
    settings = get_settings()
    if not await _open_chat_socket(websocket, settings):
        return
    request = await _receive_chat_request(websocket, settings)
    if request is None or await _refuse_unavailable_chat(websocket, settings):
        return
    turn = await _start_socket_turn(websocket, settings, request.question)
    if turn is None:
        return
    screened = screen_user_input(request.question)
    safe_question = await _answer_socket_without_agent(turn, screened)
    if safe_question is None:
        return
    if not settings.openrouter_api_keys:
        await _report_chat_not_configured(turn)
        return
    await _queue_and_relay(turn, safe_question, screened.redactions)


async def _open_chat_socket(websocket: WebSocket, settings: Settings) -> bool:
    """Accept the socket; False (and closed) unless this site's page has a live
    session.
    """
    if not _same_origin_websocket(websocket, settings):
        await websocket.close(
            code=1008, reason="Same-origin WebSocket required."
        )
        return False

    await websocket.accept()
    # Only a visitor whose page already started a session may chat; an idle or
    # ended session is reported so the page can start a fresh one.
    if "session_id" not in websocket.session:
        await websocket.send_json(
            {
                "type": "error",
                "message": "Please reload the page to start a chat session.",
            }
        )
        await websocket.close(code=1008)
        return False
    if _session_expired(websocket.session):
        await _close_idle_websocket(websocket, settings)
        return False
    return True


async def _receive_chat_request(
    websocket: WebSocket, settings: Settings
) -> ChatRequest | None:
    """The visitor's question, or None once the socket is closed."""
    try:
        # A socket that never sends its question is a zombie: close it after
        # the idle timeout and end the session.
        payload = await asyncio.wait_for(
            websocket.receive_json(),
            timeout=settings.session_idle_timeout_seconds,
        )
    except WebSocketDisconnect:
        return None
    except TimeoutError:
        session_id = websocket.session.get("session_id")
        if isinstance(session_id, str):
            _end_session(session_id)
        await _close_idle_websocket(websocket, settings)
        return None
    try:
        return ChatRequest.model_validate(payload)
    except ValidationError as error:
        message = next(
            (
                text
                for text in (
                    TOO_SHORT_MESSAGE,
                    NO_LETTERS_MESSAGE,
                    TOO_LONG_MESSAGE,
                )
                if text in str(error)
            ),
            "Please enter a valid question.",
        )
        await websocket.send_json(
            {"type": "error", "code": "invalid_question", "message": message}
        )
        await websocket.close(code=1008)
        return None


async def _refuse_unavailable_chat(
    websocket: WebSocket, settings: Settings
) -> bool:
    """True (and the socket closed) while re-indexing, out of calls or
    overloaded.
    """
    if resume_update_in_progress():
        await websocket.send_json(
            {"type": "error", "message": RESUME_UPDATING_MESSAGE}
        )
        await websocket.close(code=1013)
        return True
    if provider_exhausted() or not daily_usage(settings).available:
        await websocket.send_json(
            {
                "type": "error",
                "message": daily_limit_message(),
                "chatbot_available": False,
            }
        )
        await websocket.close(code=1008)
        return True
    if overloaded(settings):  # checked before the session question is reserved
        await websocket.send_json(
            {
                "type": "error",
                "code": "overloaded",
                "message": overload_message(settings),
                "retry_after": settings.overload_retry_after_seconds,
            }
        )
        await websocket.close(code=1013)
        return True
    return False


async def _start_socket_turn(
    websocket: WebSocket, settings: Settings, question: str
) -> "_SocketTurn | None":
    """Reserve one of the session's questions; None (and closed) when none are
    left.
    """
    reservation = _reserve_session_call(websocket.session)
    if reservation is None:
        _, calls_used = _session_usage(websocket.session)
        _audit_request(
            websocket,
            settings,
            VISITOR,
            "resume_chat",
            "session_quota_exceeded",
            {"limit": _session_limit(websocket.session)},
        )
        await websocket.send_json(
            {
                "type": "error",
                "message": SESSION_EXPIRED_MESSAGE,
                "calls_remaining": max(
                    0, _session_limit(websocket.session) - calls_used
                ),
            }
        )
        await websocket.close(code=1008)
        return None

    session_id, calls_used = reservation
    return _SocketTurn(
        websocket=websocket,
        settings=settings,
        session_id=session_id,
        question=question,
        calls_remaining=_session_limit(websocket.session) - calls_used,
    )


@dataclass
class _SocketTurn:
    """One question on the chat socket, from its reserved call to its reply."""

    websocket: WebSocket
    settings: Settings
    session_id: str
    question: str
    calls_remaining: int
    input_step: AgentStep | None = None
    answer_prefix: str = (
        ""  # small-talk reply put before the answer ("Hi! ...")
    )

    def audit(
        self, outcome: str, details: dict[str, Any] | None = None
    ) -> None:
        _audit_request(
            self.websocket,
            self.settings,
            VISITOR,
            "resume_chat",
            outcome,
            details,
        )

    def release_call(self) -> None:
        """No model answer: the question is given back."""
        _release_session_call(self.websocket.session, self.session_id)
        self.calls_remaining += 1

    async def complete(
        self,
        answer: str,
        sources: list[dict[str, Any]] | None = None,
        cached: bool = False,
        cache_type: str | None = None,
        steps: list[AgentStep] | None = None,
        blocked: bool = False,
    ) -> None:
        # Show the thought process first, then stream the text, then the final
        # event with citations, the same order as a live model answer. Every
        # answer's thought process starts with the input check.
        if self.answer_prefix:
            answer = f"{self.answer_prefix}\n\n{answer}"
        steps = list(steps or [])
        if self.input_step is not None and not any(
            item.stage == "guardrails" for item in steps
        ):
            steps.insert(0, self.input_step)
        for item in steps:
            step_event = {"type": "step", **item.model_dump()}
            if blocked:
                step_event["blocked"] = True
            await self.websocket.send_json(step_event)
        await _stream_text(self.websocket.send_json, answer)
        event = ChatStreamComplete(
            answer=answer,
            sources=sources or [],
            cached=cached,
            cache_type=cache_type,
            calls_remaining=self.calls_remaining,
            steps=steps,
            blocked=blocked,
            answer_id=_remember_answer(
                self.settings,
                self.session_id,
                self.question,
                answer,
                cache_type,
            ),
        )
        await self.websocket.send_json(event.model_dump())
        await run_in_threadpool(
            _record_chat_turn,
            self.settings,
            self.session_id,
            self.question,
            answer,
            sources,
            cache_type,
        )


async def _answer_socket_without_agent(
    turn: _SocketTurn, screened: Any
) -> str | None:
    """Replies that need no model: refusals, other languages and small talk,
    then stored answers (_send_stored_answer).

    Returns the (possibly reframed) question for the agent, or None once
    answered."""
    if screened.blocked:
        # Refusals never reach the model, so they don't use a question.
        turn.release_call()
        turn.audit(
            "guardrail_blocked",
            {
                "reasons": list(screened.reasons),
                "calls_remaining": turn.calls_remaining,
            },
        )
        await turn.complete(
            blocked_answer(screened.reasons),
            steps=[
                AgentStep(
                    stage="guardrails",
                    detail=_blocked_detail(screened.reasons),
                )
            ],
            blocked=True,
        )
        return None
    if (english_only := english_only_response(screened.text)) is not None:
        # English only for now: answered before the agent, so it's free too.
        turn.release_call()
        turn.audit("not_english", {"calls_remaining": turn.calls_remaining})
        await turn.complete(
            english_only,
            steps=[AgentStep(stage="guardrails", detail=ENGLISH_ONLY_STEP)],
        )
        return None
    turn.input_step = AgentStep(
        stage="guardrails", detail=_input_check_detail(screened.redactions)
    )
    safe_question, social_response = prepare_conversational_message(
        screened.text
    )
    if social_response is not None:
        turn.audit(
            "social_response", {"calls_remaining": turn.calls_remaining}
        )
        await turn.complete(
            social_response,
            cached=True,
            cache_type="social",
            steps=[AgentStep(stage="scope", detail=SOCIAL_STEP)],
        )
        return None
    # "Hi! Who are you? What are his skills?": greet back, answer the rest.
    turn.answer_prefix, safe_question = split_small_talk(safe_question)
    if (opinion := reframe_opinion(safe_question)) is not None:
        # "Is he the best?": no ranking, but the evidence from the resume.
        turn.answer_prefix = " ".join(
            filter(None, (turn.answer_prefix, opinion[0]))
        )
        safe_question = opinion[1]
    if await _send_stored_answer(turn, safe_question):
        return None
    return safe_question


async def _send_stored_answer(turn: _SocketTurn, safe_question: str) -> bool:
    """An assistant/site refusal, a personal-topic deferral, a stored FAQ
    answer or a conversation summary.
    """
    if is_assistant_or_site_question(safe_question):
        turn.audit(
            "out_of_scope_refused",
            {
                "calls_remaining": turn.calls_remaining,
                "reason": "assistant_or_site",
            },
        )
        await turn.complete(
            OUT_OF_SCOPE_ANSWER,
            steps=[AgentStep(stage="scope", detail=SCOPE_STEP)],
        )
        return True
    deferral = personal_topic_response(safe_question)
    if deferral is not None:
        turn.audit(
            "personal_topic_deferred",
            {"calls_remaining": turn.calls_remaining},
        )
        await turn.complete(
            deferral,
            cached=True,
            cache_type="deferral",
            steps=[AgentStep(stage="scope", detail=DEFERRAL_STEP)],
        )
        return True

    faq = _faq_answer(safe_question)
    if faq is not None:
        # Stored answer: no model call, so the visitor keeps this question.
        turn.release_call()
        turn.audit("faq_answered")
        await turn.complete(
            faq[0],
            sources=faq[1],
            cached=True,
            cache_type="faq",
            steps=[AgentStep(stage="cache", detail=faq[2])],
        )
        return True

    if is_conversation_summary_request(safe_question):
        answer, sources = await _async_conversation_summary(turn.session_id)
        turn.audit(
            "conversation_summarized",
            {
                "source_count": len(sources),
                "calls_remaining": turn.calls_remaining,
            },
        )
        await turn.complete(
            answer,
            sources=sources,
            cached=True,
            cache_type="summary",
            steps=[AgentStep(stage="evidence", detail=SUMMARY_STEP)],
        )
        return True
    return False


async def _report_chat_not_configured(turn: _SocketTurn) -> None:
    missing = ["OPENROUTER_API_KEY_1"]
    turn.audit("model_not_configured", {"missing_settings": missing})
    await turn.websocket.send_json(
        {
            "type": "error",
            "message": f"Chat is not configured. Set: {', '.join(missing)}.",
            "calls_remaining": turn.calls_remaining,
        }
    )
    await turn.websocket.close(code=1011)


async def _queue_and_relay(
    turn: _SocketTurn, safe_question: str, redactions: dict[str, int]
) -> None:
    # Produce the turn to the chat.requests log keyed by session id; the
    # partition's consumer runs the agent and streams events back on `reply`.
    job = ChatJob(
        connection=turn.websocket,
        settings=turn.settings,
        session_id=turn.session_id,
        question=safe_question,
        calls_remaining=turn.calls_remaining,
        redactions=redactions,
        reply=asyncio.Queue(),
        answer_prefix=turn.answer_prefix,
    )
    try:
        record, ahead = await chat_broker.produce(turn.session_id, job)
    except QueueFullError:
        turn.audit("queue_full")
        turn.release_call()
        await turn.websocket.send_json(
            {
                "type": "error",
                "message": overload_message(turn.settings),
                "code": "overloaded",
                "retry_after": turn.settings.overload_retry_after_seconds,
                "calls_remaining": turn.calls_remaining,
            }
        )
        await turn.websocket.close(code=1013)
        return
    await turn.websocket.send_json(
        ChatStreamQueued(
            position=ahead, partition=record.partition, offset=record.offset
        ).model_dump()
    )
    await _relay_chat_events(turn, job)


async def _relay_chat_events(turn: _SocketTurn, job: "ChatJob") -> None:
    """Pass the job's events to the socket until its answer or error."""
    while True:
        event = await job.reply.get()
        close_code = event.pop("close_code", None)
        if event.get("type") == "complete":
            await _record_completed_turn(turn, event)
        try:
            await turn.websocket.send_json(event)
        except (WebSocketDisconnect, RuntimeError):
            return
        if event.get("type") in {"complete", "error"}:
            if close_code:
                await turn.websocket.close(code=close_code)
            return


async def _record_completed_turn(
    turn: _SocketTurn, event: dict[str, Any]
) -> None:
    answer = str(event.get("answer", ""))
    event["answer_id"] = _remember_answer(
        turn.settings,
        turn.session_id,
        turn.question,
        answer,
        event.get("cache_type"),
    )
    # Recorded even if the visitor closed the tab before it arrived.
    await run_in_threadpool(
        _record_chat_turn,
        turn.settings,
        turn.session_id,
        turn.question,
        answer,
        event.get("sources"),
        event.get("cache_type"),
    )


@dataclass
class ChatJob:
    connection: HTTPConnection
    settings: Settings
    session_id: str
    question: str
    calls_remaining: int
    redactions: dict[str, int]
    reply: "asyncio.Queue[dict[str, Any]]"
    answer_prefix: str = ""


_REDACTION_NAMES = {
    "link": ("link", "links"),
    "email": ("email address", "email addresses"),
    "phone": ("phone number", "phone numbers"),
    "credit_card": ("card number", "card numbers"),
}


def _input_check_detail(redactions: dict[str, int]) -> str:
    """The thought process's guardrail step: what was checked and changed."""
    checked = (
        "Checked your message: it has real words, no hidden characters, no "
        "code or database commands"
    )
    if not redactions:
        return checked + ", no links and nothing personal. All clear."
    removed = []
    for kind, count in redactions.items():
        singular, plural = _REDACTION_NAMES.get(
            kind, (kind.replace("_", " "),) * 2
        )
        removed.append(f"{count} {singular if count == 1 else plural}")
    notes = []
    if "link" in redactions:
        notes.append("links are never opened")
    if set(redactions) - {"link"}:
        notes.append("personal details stay private")
    return f"{checked}. Removed {', '.join(removed)} ({' and '.join(notes)})."


def _blocked_detail(reasons: Sequence[str]) -> str:
    labels = {
        "sql_injection": "a database (SQL) command",
        "jailbreak": "an attempt to change the assistant's instructions",
        "code_request": "a request to write code, which is outside a resume "
        "assistant's job",
        "impersonation": "a claim to be Priyojit or an admin, which a chat "
        "can't verify",
    }
    found = sorted(
        {labels.get(reason.split(":")[0], reason) for reason in reasons}
    )
    return (
        "Checked your message: it contains "
        + " and ".join(found)
        + ", so it was set aside. Nothing was run, and no question was sent "
        "to the model."
    )


async def _handle_chat_record(record: Record) -> None:
    # Failures inside the answer are handled in _run_chat_job; anything that
    # escapes is retried by the broker and then dead-lettered
    # (_dead_letter_chat).
    await _run_chat_job(record.value)


async def _dead_letter_chat(letter: DeadLetter) -> None:
    """A chat record that failed every attempt, or waited too long: the visitor
    gets the agent-down reply (not an endless wait) and the question back."""
    job: ChatJob = letter.record.value
    _release_session_call(job.connection.session, job.session_id)
    await job.reply.put(
        {
            "type": "error",
            "message": AGENT_ERROR_MESSAGE,
            "code": "agent_error",
            "retry_after": ERROR_RETRY_SECONDS["agent_error"],
            "calls_remaining": job.calls_remaining + 1,
            "close_code": 1011,
        }
    )


class _ChatJobRun:
    """One queued chat turn being answered: its thought-process steps and
    replies.
    """

    def __init__(self, job: ChatJob) -> None:
        self.job = job
        self.calls_remaining = job.calls_remaining
        self.steps: list[AgentStep] = []
        self.model_streamed = (
            False  # set once the model's own tokens have been sent
        )
        self.drafting_announced = False
        # Every OpenRouter request behind this answer, by kind
        # (app.call_tally).
        self.llm_calls = call_tally.start()

    def audit(
        self, outcome: str, details: dict[str, Any] | None = None
    ) -> None:
        _audit_request(
            self.job.connection,
            self.job.settings,
            VISITOR,
            "resume_chat",
            outcome,
            details,
        )

    async def step(self, stage: str, detail: str) -> None:
        item = AgentStep(stage=stage, detail=detail)
        self.steps.append(item)
        await self.job.reply.put({"type": "step", **item.model_dump()})

    async def stream_token(self, text: str) -> None:
        if not self.drafting_announced:
            self.drafting_announced = True
            await self.step(
                "draft", "Writing the answer from what the resume says."
            )
            if self.job.answer_prefix:
                await self.job.reply.put(
                    ChatStreamToken(
                        text=f"{self.job.answer_prefix}\n\n"
                    ).model_dump()
                )
        self.model_streamed = True
        await self.job.reply.put(ChatStreamToken(text=text).model_dump())

    async def complete(
        self,
        answer: str,
        sources: list[dict[str, Any]] | None = None,
        cached: bool = False,
        cache_type: str | None = None,
    ) -> None:
        if self.job.answer_prefix:
            answer = f"{self.job.answer_prefix}\n\n{answer}"
        if cost := call_tally.describe(self.llm_calls):
            await self.step("usage", cost)
        if not self.model_streamed:  # cache hits and refusals: stream them too
            await _stream_text(self.job.reply.put, answer)
        await self.job.reply.put(
            ChatStreamComplete(
                answer=answer,
                sources=sources or [],
                cached=cached,
                cache_type=cache_type,
                calls_remaining=self.calls_remaining,
                steps=self.steps,
            ).model_dump()
        )

    async def fail(
        self,
        message: str,
        close_code: int,
        code: str | None = None,
        retry_after: int | None = None,
    ) -> None:
        event: dict[str, Any] = {
            "type": "error",
            "message": message,
            "calls_remaining": self.calls_remaining,
            "close_code": close_code,
        }
        if code:
            event["code"] = code
        if retry_after:
            event["retry_after"] = retry_after
        await self.job.reply.put(event)


async def _run_chat_job(job: ChatJob) -> None:
    run = _ChatJobRun(job)
    await run.step("guardrails", _input_check_detail(job.redactions))
    await _answer_chat_job(run)


async def _answer_chat_job(run: _ChatJobRun) -> None:
    """Relevance gate, answer caches, then the agent; failures become error
    events.
    """
    job, settings, safe_question = run.job, run.job.settings, run.job.question
    try:
        embeddings = OpenRouterEmbeddings(
            key_pool=key_pool(settings),
            model=settings.embedding_model,
            site_url=settings.public_base_url,
            site_name="Priyojit Chakraborty Resume",
            dimension=settings.embedding_dimension,
            max_retries=settings.embedding_max_retries,
            cache_ttl_seconds=settings.embedding_cache_ttl_seconds,
        )
        await run_in_threadpool(sync_resume_index, settings)
        query_vector = await run_in_threadpool(
            query_vector_or_none, embeddings, safe_question
        )
        decision = await _job_relevance(run, embeddings, query_vector)
        if decision is None:
            return
        cache_key = normalize_question(safe_question)
        if await _job_exact_cache_hit(run, decision, cache_key):
            return
        cache = SemanticAnswerCache(settings)
        if await _job_semantic_cache_hit(
            run, decision, cache_key, cache, query_vector
        ):
            return
        if not model_budget_available(settings):
            mark_provider_exhausted()
            run.audit("daily_model_limit_exceeded")
            await run.fail(daily_limit_message(), 1008)
            return
        answer, sources = await _job_agent_answer(
            run, embeddings, embeddings_down=query_vector is None
        )
        await _job_verify_step(run, answer, sources)
        if sources and not decision.contextual:
            ANSWER_CACHE.set(cache_key, (answer, sources))
            if query_vector is not None:
                await run_in_threadpool(
                    cache.store, safe_question, answer, query_vector, sources
                )
        run.audit(
            "agent_answered",
            {
                "source_count": len(sources),
                "calls_remaining": run.calls_remaining,
                "max_similarity": round(decision.max_similarity, 4),
                "contextual": decision.contextual,
                "unsupported": answer == UNSUPPORTED_ANSWER,
                "whole_resume": query_vector is None,
            },
        )
        await run.complete(answer, sources)
    except EmbeddingConfigurationError as error:
        await run.fail(str(error), 1011)
    except (
        Exception
    ) as error:  # service, tool or agent failure: never a broken chat
        if not isinstance(error, SERVICE_ERRORS):
            logger.exception("The agent failed while answering.")
        message, code = _service_error(error)
        run.audit(code, {"error_type": type(error).__name__})
        # Not the visitor's fault and no answer given: the question is free.
        _release_session_call(job.connection.session, job.session_id)
        run.calls_remaining += 1
        await run.fail(
            message, 1011, code=code, retry_after=ERROR_RETRY_SECONDS.get(code)
        )


async def _job_relevance(
    run: _ChatJobRun, embeddings: Any, query_vector: list[float] | None
) -> Any:
    """The relevance decision, or None after refusing an off-topic question."""
    if query_vector is None:  # embeddings down: no gate, the whole resume
        await run.step("scope", WHOLE_RESUME_STEP)
        return WHOLE_RESUME_DECISION
    settings, safe_question = run.job.settings, run.job.question
    retriever = HybridRetriever(settings, embeddings)
    previous_question = await _async_session_previous_question(
        run.job.session_id
    )
    decision = await run_in_threadpool(
        assess_relevance,
        retriever,
        safe_question,
        query_vector,
        previous_question,
    )
    if not decision.related:
        await run.step("scope", SCOPE_STEP)
        run.audit(
            "out_of_scope_refused",
            {
                "calls_remaining": run.calls_remaining,
                "max_similarity": round(decision.max_similarity, 4),
            },
        )
        await run.complete(OUT_OF_SCOPE_ANSWER)
        return None
    await run.step(
        "scope",
        "Read this as a follow-up to your previous question."
        if decision.contextual
        else "This is a question about Priyojit's resume.",
    )
    return decision


async def _job_exact_cache_hit(
    run: _ChatJobRun, decision: Any, cache_key: str
) -> bool:
    """Answered from the recent-answers cache (never for follow-ups)."""
    if decision.contextual:
        return False
    ANSWER_CACHE.ttl_seconds = run.job.settings.answer_cache_ttl_seconds
    exact_hit = ANSWER_CACHE.get(cache_key)
    if exact_hit is None:
        return False
    await run.step(
        "cache", "This was asked recently, so here's the answer straight away."
    )
    run.audit("answer_cache_hit", {"calls_remaining": run.calls_remaining})
    await run.complete(
        exact_hit[0], exact_hit[1], cached=True, cache_type="ttl"
    )
    return True


async def _job_semantic_cache_hit(
    run: _ChatJobRun,
    decision: Any,
    cache_key: str,
    cache: SemanticAnswerCache,
    query_vector: list[float] | None,
) -> bool:
    """Answered from a similar earlier question (never for follow-ups, nor
    while the embeddings are down)."""
    cache_hit = (
        None
        if decision.contextual or query_vector is None
        else await run_in_threadpool(cache.lookup, query_vector)
    )
    if cache_hit is None:
        return False
    cached_answer, cached_sources = cache_hit
    await run.step(
        "cache",
        "A similar question was answered earlier, so here's that answer "
        "straight away.",
    )
    ANSWER_CACHE.set(cache_key, (cached_answer, cached_sources))
    run.audit("semantic_cache_hit", {"calls_remaining": run.calls_remaining})
    await run.complete(
        cached_answer, cached_sources, cached=True, cache_type="semantic"
    )
    return True


async def _job_agent_answer(
    run: _ChatJobRun, embeddings: Any, embeddings_down: bool = False
) -> tuple[str, list[dict[str, Any]]]:
    """The agent's answer, sent back for revision while a draft would fail
    checks.
    """
    job, settings = run.job, run.job.settings
    sub_questions = decompose_question(job.question)
    if len(sub_questions) > 1:
        await run.step("plan", _plan_detail(sub_questions))
    agent = _get_resume_agent(settings, embeddings)
    _touch_thread(agent, job.session_id, settings.max_conversation_sessions)
    config = _agent_config(job.session_id)
    seen_messages: set[str] = set()  # node updates repeat earlier messages
    agent_context = ResumeAgentContext(
        principal=VISITOR,
        sub_questions=sub_questions if len(sub_questions) > 1 else [],
        embeddings_down=embeddings_down,
    )

    async def run_agent(content: str, stream_tokens: bool) -> None:
        stream = agent.astream(
            {"messages": [{"role": "user", "content": content}]},
            config=config,
            context=agent_context,
            stream_mode=["messages", "updates"],
        )
        await _relay_agent_stream(run, stream, seen_messages, stream_tokens)

    await run_agent(agent_question(job.question), stream_tokens=True)
    state = await agent.aget_state(config)
    turns = 1
    while turns < settings.agent_max_iterations:
        # A draft that would fail verification goes back to the agent with
        # the exact problem (AGENT_MAX_ITERATIONS attempts in all). The
        # revised answer replaces the streamed draft on "complete".
        revision = _revision_request(state.values.get("messages", []))
        if revision is None or not model_budget_available(settings):
            break
        await run.step("verify", REVISION_STEP)
        with call_tally.phase("revision"):
            await run_agent(revision, stream_tokens=False)
        state = await agent.aget_state(config)
        turns += 1
    return _extract_agent_answer(state.values.get("messages", []), turns)


async def _relay_agent_stream(
    run: _ChatJobRun, stream: Any, seen_messages: set[str], stream_tokens: bool
) -> None:
    """One agent run: node updates become steps, model tokens stream out."""
    async for mode, payload in stream:
        if mode == "updates":
            for detail in _agent_update_steps(payload, seen_messages):
                await run.step(*detail)
            continue
        message_chunk, _metadata = payload
        if getattr(message_chunk, "type", None) not in {
            "AIMessageChunk",
            "ai",
        }:
            continue
        text = _chunk_text(getattr(message_chunk, "content", None))
        if text and stream_tokens:
            await run.stream_token(text)


async def _job_verify_step(
    run: _ChatJobRun, answer: str, sources: list[dict[str, Any]]
) -> None:
    if sources:
        pages = sorted({int(source["page"]) for source in sources})
        await run.step(
            "verify",
            "Double-checked every point against the resume "
            f"({_page_phrase(pages)}).",
        )
    elif answer.endswith(PROFILE_NOTE_FOOTER):
        await run.step("verify", PROFILE_FAQ_STEP)
    else:
        await run.step(
            "verify",
            "Couldn't back this up with the resume, so I won't guess.",
        )


def model_budget_available(settings: Settings) -> bool:
    """Are there OpenRouter requests (any key) left today for an agent run?"""
    return daily_usage(settings).available


# What the visitor reads when an answer fails. None of these count as a
# question.
MODEL_BUSY_MESSAGE = (
    "I'm a little swamped right now: all my free model keys are busy. Your "
    "question wasn't counted. Give me a minute and ask again?"
)
TOOL_ERROR_MESSAGE = (
    "Sorry, I couldn't open Priyojit's resume just now; my search hit a "
    "hiccup. Your question wasn't counted. Please try again in a few seconds."
)
AGENT_ERROR_MESSAGE = (
    "Sorry, I'm feeling a bit under the weather and couldn't finish that "
    "answer. "
    "Your question wasn't counted. Please try again in a little while."
)
SERVICE_ERROR_MESSAGE = (
    "Sorry, I can't reach the services I need right now, so I'm down for a "
    "moment. Your question wasn't counted. Please try again in a minute."
)
ERROR_RETRY_SECONDS = {
    "model_busy": 60,
    "tool_error": 15,
    "agent_error": 30,
    "service_error": 60,
}
SERVICE_ERRORS = (
    httpx.HTTPError,
    requests.RequestException,
    psycopg.Error,
    APIError,
    BotoCoreError,
    EmbeddingResponseError,
)


def _service_error(error: Exception) -> tuple[str, str]:
    """(message, code) for a failed answer. A 429 reaches here only after every
    key refused it (the key pool retries the next key at once and tenacity
    tries again): "daily_limit" when no key has requests left today,
    "model_busy" when they are only rate-limited for the moment. "tool_error":
    the resume search failed after its retries; "service_error": the model or
    database could not be reached; "agent_error": anything else that went wrong
    in the agent."""
    if is_daily_limit_error(error):
        pool = key_pool(get_settings())
        if pool is None or pool.usage().remaining <= 0:
            mark_provider_exhausted()
            return daily_limit_message(), "daily_limit"
        return MODEL_BUSY_MESSAGE, "model_busy"
    if isinstance(error, ResumeSearchUnavailable):
        return TOOL_ERROR_MESSAGE, "tool_error"
    if isinstance(error, SERVICE_ERRORS):
        return SERVICE_ERROR_MESSAGE, "service_error"
    return AGENT_ERROR_MESSAGE, "agent_error"


def _service_error_message(error: Exception) -> str:
    return _service_error(error)[0]


def _chunk_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


def _page_phrase(pages: Sequence[int]) -> str:
    """'page 2', 'pages 1 and 2', 'pages 1, 2 and 3'."""
    labels = [str(page) for page in pages]
    if len(labels) == 1:
        return f"page {labels[0]}"
    return f"pages {', '.join(labels[:-1])} and {labels[-1]}"


def _plan_detail(sub_questions: Sequence[str]) -> str:
    """The thought-process step for a message holding several questions."""
    listed = " ".join(
        f"({n}) {question}" for n, question in enumerate(sub_questions, 1)
    )
    return (
        f"Elementary! Your message holds {len(sub_questions)} questions, so "
        f"I'll investigate each one: {listed}"
    )


def _agent_update_steps(
    payload: Any, seen: set[str] | None = None
) -> list[tuple[str, str]]:
    """Turn LangGraph node updates into user-facing thought-process steps.

    Middleware nodes can repeat messages already reported; `seen` (message ids)
    makes each search and its result appear once."""
    steps: list[tuple[str, str]] = []
    if not isinstance(payload, dict):
        return steps
    updates = [
        update for update in payload.values() if isinstance(update, dict)
    ]
    for update in updates:
        for message in update.get("messages", None) or []:
            steps.extend(_message_steps(message, seen))
    return steps


def _message_steps(
    message: Any, seen: set[str] | None
) -> list[tuple[str, str]]:
    """The searches a new message starts, then what a tool message found."""
    if not _is_new_message(message, seen):
        return []
    steps = [
        _tool_call_step(call)
        for call in getattr(message, "tool_calls", None) or []
    ]
    if getattr(message, "type", None) == "tool":
        steps.append(_tool_result_step(message))
    return steps


def _is_new_message(message: Any, seen: set[str] | None) -> bool:
    """False for a message (by id) already reported; records new ones in
    ``seen``.
    """
    identity = getattr(message, "id", None) or getattr(
        message, "tool_call_id", None
    )
    if seen is None or not identity:
        return True
    if identity in seen:
        return False
    seen.add(str(identity))
    return True


def _tool_call_step(call: dict[str, Any]) -> tuple[str, str]:
    """A search the agent started: one query or several decomposed ones."""
    args = call.get("args") or {}
    query = str(args.get("query", "")).strip()
    queries = [
        str(item).strip()
        for item in (args.get("queries") or [])
        if str(item).strip()
    ]
    if len(queries) > 1:
        return (
            "search",
            "Looking through Priyojit's resume for each question: "
            + " ".join(
                f"({n}) {q[:100]}" for n, q in enumerate(queries[:4], 1)
            ),
        )
    return (
        "search",
        f"Looking through Priyojit's resume for “{query[:120]}”."
        if query
        else "Looking through Priyojit's resume.",
    )


def _tool_result_step(message: Any) -> tuple[str, str]:
    """What a search returned: the sections found, a limit, or nothing."""
    content = _chunk_text(getattr(message, "content", None))
    found = TOOL_SOURCE_PATTERN.findall(content)
    if found:
        pages = sorted({int(page) for _, page in found})
        noun = "section" if len(found) == 1 else "sections"
        return (
            "evidence",
            f"Found {len(found)} relevant {noun} on {_page_phrase(pages)}.",
        )
    if "limit" in content.casefold():
        return ("search", "Already have what I need from the resume.")
    return ("evidence", "The resume doesn't seem to cover this.")


chat_broker = MessageBroker(
    topic="chat.requests",
    handler=_handle_chat_record,
    partitions=session_settings.chat_queue_partitions,
    max_queued_per_partition=session_settings.chat_queue_capacity,
    max_attempts=2,
    # A question that waited this long has most likely been abandoned: don't
    # spend model requests on it.
    max_age_seconds=300,
    on_dead_letter=_dead_letter_chat,
)


@app.get("/api/queue", include_in_schema=False)
def queue_stats() -> dict[str, Any]:
    return chat_broker.stats()
