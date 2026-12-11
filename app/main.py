import asyncio
import functools
import hashlib
import logging
import os
import re
import secrets
import threading
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import anyio.to_thread
import httpx
import psycopg
import requests
from botocore.exceptions import BotoCoreError
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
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
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import HTTPConnection

from app.access_control import VISITOR, Principal
from app.admin import resume_update_in_progress
from app.admin import router as admin_router
from app.agent import ResumeAgentContext, build_resume_agent
from app.assets import version_asset_links
from app.audit import record_audit_event
from app.certificates import (
    ensure_certificates_table,
    fetch_icon,
    get_certificate_url,
    list_certificates,
    sync_extracted_certificates,
)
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
    is_conversation_summary_request,
    is_resume_overview_request,
    is_resume_summary_request,
    personal_topic_response,
    prepare_conversational_message,
    summarize_conversation,
)
from app.crawl_protection import NO_INDEX, is_direct_asset_view, robots_tag
from app.crawl_protection import robots_txt as build_robots_txt
from app.crawl_protection import should_block as should_block_crawler
from app.crawl_protection import sitemap_xml as build_sitemap_xml
from app.database import reserve_daily_call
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

FAQ_STEP = "This is one of the frequently asked questions, so here's the verified answer straight away."
PROFILE_FAQ_STEP = (
    "This is one of the frequently asked questions, answered with details Priyojit "
    "shared himself."
)
from app.guardrails import (
    BLOCKED_INPUT_ANSWER,
    PROFILE_NOTE_FOOTER,
    TOOL_SOURCE_PATTERN,
    UNSUPPORTED_ANSWER,
    enforce_resume_citations,
    screen_user_input,
)
from app.index_sync import ensure_index_current
from app.load_shedding import overload_message, overloaded, should_shed
from app.message_queue import MessageBroker, QueueFullError, Record
from app.retrieval import ANSWER_CACHE, HybridRetriever, SemanticAnswerCache
from app.settings import PROJECT_ROOT, Settings
from app.storage import (
    RESUME_DOWNLOAD_NAME,
    S3ConfigurationError,
    create_resume_download_url,
    create_resume_page_url,
    restore_resume_from_storage,
    s3_delivery_available,
    validate_resume_page,
)
from app.usage import (
    daily_limit_message,
    daily_usage,
    is_daily_limit_error,
    mark_provider_exhausted,
    provider_exhausted,
)

PDF_ROUTES = {"/api/resume/view", "/api/resume/download"}

STATIC_DIR = PROJECT_ROOT / "static"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
SESSION_CALL_LIMIT = Settings().session_question_limit  # 5 questions per session
SESSION_EXPIRED_MESSAGE = (
    "Unfortunately, the number of calls for this session has expired. You can try "
    "with a new session or call Priyojit to get more details."
)
RESUME_UPDATING_MESSAGE = (
    "A new resume is being loaded and will be live within 10 minutes. Please try "
    "again shortly, or contact Priyojit directly for details."
)
OUT_OF_SCOPE_ANSWER = (
    "I can only help with questions about Priyojit's resume, experience, "
    "projects, and skills."
)
_agent_lock = threading.Lock()
_resume_agent: Any | None = None
_session_usage_lock = threading.Lock()
_session_call_counts: dict[str, int] = {}


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=2, max_length=500)

    @field_validator("question")
    @classmethod
    def question_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Question must contain non-whitespace characters.")
        return value


class CitationSource(BaseModel):
    id: str = Field(pattern=r"^S[1-5]$")
    page: int = Field(ge=1)
    url: str = Field(pattern=r"^/api/resume/page/[1-9]\d*$")
    # The cited resume passage, so the viewer can find and highlight it.
    quote: str = Field(default="", max_length=600)


class AgentStep(BaseModel):
    """One user-visible step of the agent's thought process (not raw reasoning)."""

    stage: Literal["guardrails", "scope", "cache", "search", "evidence", "draft", "verify"]
    detail: str


class ChatResponse(BaseModel):
    answer: str
    sources: list[CitationSource] = Field(default_factory=list)
    cached: bool = False
    cache_type: str | None = None
    calls_remaining: int
    steps: list[AgentStep] = Field(default_factory=list)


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


async def _stream_text(emit: Callable[[dict[str, Any]], Awaitable[None]], text: str) -> None:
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
    daily_limit: int = 0
    daily_used: int = 0
    daily_remaining: int = 0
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
    yield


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


def sync_resume_index(settings: Settings) -> None:
    """Rebuild the index if the resume PDF changed; never fail the caller."""
    try:
        ensure_index_current(settings)
    except Exception:
        logger.exception("Resume index sync failed; continuing with the existing index.")


def _startup_maintenance(settings: Settings) -> None:
    # Ephemeral disks (Render): restore an admin-uploaded PDF before indexing, so
    # the image's older bundled copy is never re-indexed over it.
    restore_resume_from_storage(settings)
    try:
        ensure_contact_table(settings.database_url)
        ensure_certificates_table(settings.database_url)
        ensure_chat_log_table(settings.database_url)
        # Queue certificates found in the PDF for admin review (never auto-published).
        sync_extracted_certificates(settings)
    except psycopg.Error:
        logger.exception("Could not create the contact/certificates/chat tables.")
    sync_resume_index(settings)


def start_index_sync() -> None:
    threading.Thread(
        target=_startup_maintenance, args=(Settings(),), daemon=True, name="startup-maintenance"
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
    settings = Settings()
    try:
        url = get_certificate_url(settings, certificate_id)
    except psycopg.Error:
        url = None
    if url is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    body, content_type = fetch_icon(url, urlsplit(url).hostname or "")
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
    """Store a contact-form message so the owner can read it (and email them)."""
    sent = int(http_request.session.get("contact_sent", 0))
    if sent >= CONTACT_LIMIT_PER_SESSION:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Thanks! You've already sent a few messages; Priyojit will be in touch.",
        )
    session_id = http_request.session.setdefault("session_id", secrets.token_urlsafe(18))
    try:
        message_id = store_contact_message(
            settings, request, hashlib.sha256(session_id.encode()).hexdigest()
        )
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Your message couldn't be saved right now; please email Priyojit directly.",
        ) from error
    http_request.session["contact_sent"] = sent + 1
    notify_owner_async(settings, message_id, request)
    _audit_request(http_request, settings, VISITOR, "contact_form", "stored")
    return ContactResponse(
        message="Thanks for reaching out! Your message was delivered to Priyojit."
    )


@app.middleware("http")
async def apply_security_headers(request: Request, call_next):
    path = request.url.path
    # Anti-crawling: robots.txt is only a request, so known AI crawlers and
    # scraping clients are refused outright (robots/security.txt stay readable).
    if should_block_crawler(path, request.headers.get("user-agent", "")):
        response = PlainTextResponse(
            "Automated access to this site is not permitted.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
        response.headers["X-Robots-Tag"] = NO_INDEX
        return response
    # Static assets (JS, CSS, the social banner) load inside the page only;
    # opening one in the address bar, a new tab or a frame is refused.
    if is_direct_asset_view(
        path,
        request.headers.get("sec-fetch-dest", ""),
        request.headers.get("sec-fetch-mode", ""),
    ):
        response = PlainTextResponse(
            "This file is part of the website and can't be opened directly.",
            status_code=status.HTTP_403_FORBIDDEN,
            headers={"Cache-Control": "no-store", "X-Robots-Tag": NO_INDEX},
        )
        return response
    # 512 MB hosts: refuse new expensive work with 429 before memory runs out.
    if (
        request.method == "POST"
        and should_shed(request.url.path)
        and overloaded(session_settings)
    ):
        response = JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "detail": overload_message(session_settings),
                "code": "overloaded",
                "retry_after": session_settings.overload_retry_after_seconds,
            },
            headers={"Retry-After": str(session_settings.overload_retry_after_seconds)},
        )
    else:
        response = await call_next(request)
    public_origin = urlsplit(session_settings.public_base_url)
    websocket_scheme = "wss" if public_origin.scheme == "https" else "ws"
    websocket_origin = f"{websocket_scheme}://{public_origin.netloc}"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["X-Robots-Tag"] = robots_tag(path, session_settings.allow_search_indexing)
    if request.url.path in PDF_ROUTES:
        # The page CSP (object-src 'none') and COEP block the browser's built-in
        # PDF viewer, so the app-served PDF gets a viewer-compatible policy.
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        response.headers["Cache-Control"] = "no-store"
        return response
    response.headers["Cross-Origin-Embedder-Policy"] = "require-corp"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; font-src 'self'; "
        f"connect-src 'self' {websocket_origin}; "
        "form-action 'self' mailto:; base-uri 'self'; frame-ancestors 'none'; "
        "object-src 'none'"
    )
    if request.url.path.startswith(("/api/", "/admin")):
        response.headers["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/static/") or request.url.path in {
        "/",
        "/privacy",
        "/resume/viewer",
    }:
        # Pages and their scripts/styles: always revalidate (cheap 304s via ETag),
        # so a deploy never leaves a browser on an old app.js. Asset links also
        # carry a content-hash ?v= (app.assets), which changes on every edit.
        response.headers.setdefault("Cache-Control", "no-cache")
    _reset_stale_visitor(request, response)
    return response


SITE_VERSION_COOKIE = "site_version"
# Cookies this site sets; reset when a visitor returns after a new deploy.
SITE_COOKIES = ("resume_session", "admin_login_csrf")
_PAGE_PATHS = {"/", "/privacy", "/admin", "/resume/viewer"}


def site_version() -> str:
    """The deployed commit (Render sets RENDER_GIT_COMMIT); empty when local."""
    return os.environ.get("RENDER_GIT_COMMIT", "")[:12]


def _reset_stale_visitor(request: Request, response: Response) -> None:
    """After a deploy, give returning visitors a clean start.

    On a page load (not API calls, which would race each other) from a browser
    whose site_version cookie is older than the deployed commit: clear this
    site's HTTP cache (Clear-Site-Data) and its cookies (chat session, admin
    sign-in), then record the new version. First-time visitors only get the
    version cookie. Does nothing when no commit is known (local runs).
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
        response.headers["Clear-Site-Data"] = '"cache"'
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


def _get_resume_agent(settings: Settings, embeddings: OpenRouterEmbeddings) -> Any:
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
    pages; profile notes Priyojit shared (not in the resume) carry no citations.
    Returns (answer, sources, thought-process step text).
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
    if "[S" not in answer:  # answers without inline markers cite all their pages
        answer = f"{answer} " + "".join(f"[{source['id']}]" for source in sources)
    return answer, sources, FAQ_STEP


def _agent_answer(
    agent: Any,
    question: str,
    session_id: str,
    principal: Principal,
) -> tuple[str, list[dict[str, int | str]]]:
    _touch_thread(agent, session_id, Settings().max_conversation_sessions)
    result = agent.invoke(
        {"messages": [{"role": "user", "content": question}]},
        config={"configurable": {"thread_id": session_id}},
        context=ResumeAgentContext(principal=principal),
    )
    return _extract_agent_answer(result["messages"])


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


def _max_similarity(results: Sequence[dict[str, Any]]) -> float:
    return max((float(item.get("similarity", 0.0)) for item in results), default=0.0)


def assess_relevance(
    retriever: HybridRetriever,
    question: str,
    query_vector: list[float],
    previous_question: str | None,
) -> RelevanceDecision:
    """Decide whether a question is about the resume before spending a model call.

    Follow-ups such as "Which model did he train for it?" carry no resume terms on
    their own, so when the standalone check fails and the session has a previous
    question, the check is repeated on the two questions together.
    """
    results = retriever.search(question, query_vector=query_vector)
    similarity = _max_similarity(results)
    if retriever.is_resume_related(results) or is_resume_overview_request(question):
        return RelevanceDecision(related=True, max_similarity=similarity)
    if previous_question:
        contextual_results = retriever.search(f"{previous_question}\n{question}")
        if retriever.is_resume_related(contextual_results):
            return RelevanceDecision(
                related=True,
                contextual=True,
                max_similarity=_max_similarity(contextual_results),
            )
    return RelevanceDecision(related=False, max_similarity=similarity)


def _extract_agent_answer(
    messages: Sequence[Any],
) -> tuple[str, list[dict[str, int | str]]]:
    latest_user_index = max(
        (index for index, message in enumerate(messages) if message.type == "human"),
        default=-1,
    )
    tool_results = [
        message.content
        for message in messages[latest_user_index + 1 :]
        if message.type == "tool" and isinstance(message.content, str)
    ]
    for message in reversed(messages):
        content = getattr(message, "content", None)
        if getattr(message, "type", None) == "ai" and content:
            if isinstance(content, str):
                return enforce_resume_citations(content, tool_results, PROFILE_NOTE_IDS)
            if isinstance(content, list):
                answer = "".join(
                    block.get("text", "")
                    for block in content
                    if isinstance(block, dict) and block.get("type") == "text"
                )
                return enforce_resume_citations(answer, tool_results, PROFILE_NOTE_IDS)
    return UNSUPPORTED_ANSWER, []


def _session_usage(session: dict[str, Any]) -> tuple[str, int]:
    session_id = session.setdefault("session_id", secrets.token_urlsafe(18))
    with _session_usage_lock:
        used = _session_call_counts.get(
            session_id,
            min(int(session.get("chat_calls_used", 0)), SESSION_CALL_LIMIT),
        )
        _session_call_counts[session_id] = used
    return session_id, used


def _reserve_session_call(session: dict[str, Any]) -> tuple[str, int] | None:
    session_id = session.setdefault("session_id", secrets.token_urlsafe(18))
    with _session_usage_lock:
        used = _session_call_counts.get(
            session_id,
            min(int(session.get("chat_calls_used", 0)), SESSION_CALL_LIMIT),
        )
        if used >= SESSION_CALL_LIMIT:
            return None
        used += 1
        _session_call_counts[session_id] = used
        session["chat_calls_used"] = used
    return session_id, used


def _same_origin_websocket(websocket: WebSocket, settings: Settings) -> bool:
    origin = websocket.headers.get("origin")
    host = websocket.headers.get("host", "").casefold()
    if not origin or not host:
        return False
    origin_parts = urlsplit(origin)
    configured_parts = urlsplit(settings.public_base_url)
    configured_origin = (
        origin_parts.scheme == configured_parts.scheme
        and origin_parts.netloc.casefold() == configured_parts.netloc.casefold()
    )
    request_origin = (
        origin_parts.netloc.casefold() == host
        and origin_parts.scheme
        in ({"https", "wss"} if websocket.url.scheme == "wss" else {"http", "ws"})
    )
    return origin_parts.path == "" and (configured_origin or request_origin)


def _audit_request(
    request: HTTPConnection,
    settings: Settings,
    principal: Principal,
    action: str,
    outcome: str,
    details: dict[str, Any] | None = None,
) -> None:
    session_id = request.session.setdefault("session_id", secrets.token_urlsafe(18))
    try:
        record_audit_event(settings, principal, session_id, action, outcome, details)
    except psycopg.Error as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Audit logging is unavailable; the request was not completed.",
        ) from error


@functools.lru_cache(maxsize=4)
def _render_home(public_base_url: str, modified_ns: int) -> str:
    """index.html with the canonical/Open Graph/JSON-LD base URL filled in."""
    html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("__PUBLIC_BASE_URL__", escape(public_base_url.rstrip("/")))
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
        _render_home(session_settings.public_base_url, page.stat().st_mtime_ns)
    )


@app.get("/privacy", include_in_schema=False)
def privacy_page() -> FileResponse:
    return FileResponse(TEMPLATES_DIR / "privacy.html")


@app.get("/api/health")
def health() -> dict[str, str]:
    # Render sets RENDER_GIT_COMMIT on every deploy; the CD workflow polls this
    # to confirm the new commit is the one serving traffic.
    commit = site_version()
    return {"status": "ok", "commit": commit} if commit else {"status": "ok"}


@app.get("/api/models")
def model_info(settings: SettingsDependency) -> dict[str, Any]:
    return {
        "provider": "OpenRouter",
        "llm_model": settings.openrouter_model,
        "llm_free": settings.openrouter_model.endswith(":free"),
        "embedding_model": settings.embedding_model,
        "embedding_free": settings.embedding_model.endswith(":free"),
        "embedding_dimensions": settings.embedding_dimension,
    }


@app.get("/api/faqs", response_model=FAQResponse)
def faqs() -> FAQResponse:
    return FAQResponse(items=list(FAQS))


@app.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
def robots_txt(settings: SettingsDependency) -> PlainTextResponse:
    return PlainTextResponse(
        build_robots_txt(settings.public_base_url, settings.allow_search_indexing),
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml(settings: SettingsDependency) -> Response:
    # Lists the home page only (never the API, PDF or admin); empty when
    # ALLOW_SEARCH_INDEXING=false. lastmod follows the resume PDF.
    lastmod = datetime.fromtimestamp(settings.resume_pdf_path.stat().st_mtime, UTC)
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
    expires = (datetime.now(UTC) + timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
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
        "/.well-known/security.txt", status_code=status.HTTP_301_MOVED_PERMANENTLY
    )


@app.get("/api/session", response_model=SessionStatus)
def session_status(request: Request) -> SessionStatus:
    _, used = _session_usage(request.session)
    daily = daily_usage(get_settings())
    return SessionStatus(
        limit=SESSION_CALL_LIMIT,
        used=used,
        remaining=SESSION_CALL_LIMIT - used,
        daily_limit=daily.limit,
        daily_used=daily.used,
        daily_remaining=daily.remaining,
        chatbot_available=daily.available,
        unavailable_message=None if daily.available else daily_limit_message(),
        daily_resets_at=daily.resets_at,
        daily_resets_label=daily.resets_at_label,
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
) -> Response:
    if s3_delivery_available(settings):
        try:
            url = create_resume_download_url(settings)
        except (S3ConfigurationError, BotoCoreError) as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Resume download is temporarily unavailable; check the S3 configuration.",
            ) from error
        _audit_request(
            request, settings, VISITOR, "resume_download", "presigned_url_created"
        )
        return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    _audit_request(request, settings, VISITOR, "resume_download", "served_by_app")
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
            request, settings, VISITOR, "resume_citation", "served_by_app", {"page": page_number}
        )
        return RedirectResponse(
            app.url_path_for("view_resume") + f"#page={page_number:d}", status_code=307
        )
    try:
        url = create_resume_page_url(settings, page_number)
    except (S3ConfigurationError, BotoCoreError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Resume citation is temporarily unavailable; check the S3 configuration.",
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
            status_code=status.HTTP_404_NOT_FOUND, detail="Resume page not found."
        ) from error
    _audit_request(
        request, settings, VISITOR, "resume_citation", "viewer_opened", {"page": int(page)}
    )
    template = TEMPLATES_DIR / "viewer.html"
    return HTMLResponse(_render_viewer(template.stat().st_mtime_ns))


def _chat_outcome(answer: str, cache_type: str | None) -> str:
    if answer == BLOCKED_INPUT_ANSWER:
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
    """Store a completed turn for the admin chat history (redacted question only)."""
    if not session_id or settings.chat_log_max_conversations <= 0:
        return
    screened = screen_user_input(raw_question)
    question = BLOCKED_QUESTION_PLACEHOLDER if screened.blocked else screened.text
    record_chat_turn(
        settings.database_url,
        hashlib.sha256(session_id.encode()).hexdigest(),
        question,
        answer,
        _chat_outcome(answer, cache_type),
        sources,
        settings.chat_log_max_conversations,
    )


@app.post("/api/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    http_request: Request,
    settings: SettingsDependency,
) -> ChatResponse:
    response = _answer_chat(request, http_request, settings)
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
    if resume_update_in_progress():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=RESUME_UPDATING_MESSAGE,
        )
    if provider_exhausted():
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=daily_limit_message()
        )
    reservation = _reserve_session_call(http_request.session)
    if reservation is None:
        _, calls_used = _session_usage(http_request.session)
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "session_quota_exceeded",
            {"limit": SESSION_CALL_LIMIT},
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=SESSION_EXPIRED_MESSAGE,
        )
    session_id, calls_used = reservation
    calls_remaining = SESSION_CALL_LIMIT - calls_used
    screened = screen_user_input(request.question)
    if screened.blocked:
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "guardrail_blocked",
            {"reasons": list(screened.reasons), "calls_remaining": calls_remaining},
        )
        return ChatResponse(
            answer=BLOCKED_INPUT_ANSWER,
            calls_remaining=calls_remaining,
            steps=[AgentStep(stage="guardrails", detail=_blocked_detail(screened.reasons))],
        )
    safe_question, social_response = prepare_conversational_message(screened.text)
    if social_response is not None:
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "social_response",
            {"calls_remaining": calls_remaining},
        )
        return ChatResponse(
            answer=social_response,
            cached=True,
            cache_type="social",
            calls_remaining=calls_remaining,
        )

    deferral = personal_topic_response(safe_question)
    if deferral is not None:
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "personal_topic_deferred",
            {"calls_remaining": calls_remaining},
        )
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
        _audit_request(http_request, settings, principal, "resume_chat", "faq_answered")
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
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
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

    missing = [
        name
        for name, value in (
            ("OPENROUTER_LLM_API_KEY", settings.openrouter_llm_api_key),
            (
                "OPENROUTER_EMBEDDING_API_KEY",
                settings.openrouter_embedding_api_key,
            ),
        )
        if not value
    ]
    if missing:
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "model_not_configured",
            {"missing_settings": missing},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Chat is not configured. Set: {', '.join(missing)}.",
        )

    try:
        embeddings = OpenRouterEmbeddings(
            api_key=settings.openrouter_embedding_api_key,
            model=settings.embedding_model,
            site_url=settings.public_base_url,
            site_name="Priyojit Chakraborty Resume",
            dimension=settings.embedding_dimension,
            max_retries=settings.embedding_max_retries,
        )
        sync_resume_index(settings)
        query_vector = embeddings.embed_query(safe_question)
        retriever = HybridRetriever(settings, embeddings)
        decision = assess_relevance(
            retriever,
            safe_question,
            query_vector,
            _session_previous_question(session_id),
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
        cache_hit = None if decision.contextual else cache.lookup(query_vector)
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

        if not reserve_daily_call(
            settings.database_url,
            settings.openrouter_daily_max_calls,
        ):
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
        answer, sources = _agent_answer(agent, agent_question(safe_question), session_id, principal)
        if sources and not decision.contextual:
            cache.store(safe_question, answer, query_vector, sources)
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
    except (
        httpx.HTTPError,
        requests.RequestException,
        psycopg.Error,
        APIError,
        BotoCoreError,
        EmbeddingResponseError,
    ) as error:
        _audit_request(
            http_request,
            settings,
            principal,
            "resume_chat",
            "service_error",
            {"error_type": type(error).__name__},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_service_error_message(error),
        ) from error
    except EmbeddingConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error


@app.websocket("/api/chat/stream")
async def chat_stream(websocket: WebSocket) -> None:
    settings = get_settings()
    if not _same_origin_websocket(websocket, settings):
        await websocket.close(code=1008, reason="Same-origin WebSocket required.")
        return

    await websocket.accept()
    try:
        payload = await websocket.receive_json()
    except WebSocketDisconnect:
        return
    try:
        request = ChatRequest.model_validate(payload)
    except ValidationError:
        await websocket.send_json(
            {"type": "error", "message": "Please enter a valid question."}
        )
        await websocket.close(code=1008)
        return

    if resume_update_in_progress():
        await websocket.send_json({"type": "error", "message": RESUME_UPDATING_MESSAGE})
        await websocket.close(code=1013)
        return
    if provider_exhausted():
        await websocket.send_json(
            {"type": "error", "message": daily_limit_message(), "chatbot_available": False}
        )
        await websocket.close(code=1008)
        return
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
        return

    reservation = _reserve_session_call(websocket.session)
    if reservation is None:
        _, calls_used = _session_usage(websocket.session)
        _audit_request(
            websocket,
            settings,
            VISITOR,
            "resume_chat",
            "session_quota_exceeded",
            {"limit": SESSION_CALL_LIMIT},
        )
        await websocket.send_json(
            {
                "type": "error",
                "message": SESSION_EXPIRED_MESSAGE,
                "calls_remaining": SESSION_CALL_LIMIT - calls_used,
            }
        )
        await websocket.close(code=1008)
        return

    session_id, calls_used = reservation
    calls_remaining = SESSION_CALL_LIMIT - calls_used

    async def send_complete(
        answer: str,
        sources: list[dict[str, Any]] | None = None,
        cached: bool = False,
        cache_type: str | None = None,
        steps: list[AgentStep] | None = None,
    ) -> None:
        # Show the thought process first, then stream the text, then the final
        # event with citations, the same order as a live model answer.
        for item in steps or []:
            await websocket.send_json({"type": "step", **item.model_dump()})
        await _stream_text(websocket.send_json, answer)
        event = ChatStreamComplete(
            answer=answer,
            sources=sources or [],
            cached=cached,
            cache_type=cache_type,
            calls_remaining=calls_remaining,
            steps=steps or [],
        )
        await websocket.send_json(event.model_dump())
        await run_in_threadpool(
            _record_chat_turn, settings, session_id, request.question, answer, sources, cache_type
        )

    screened = screen_user_input(request.question)
    if screened.blocked:
        _audit_request(
            websocket,
            settings,
            VISITOR,
            "resume_chat",
            "guardrail_blocked",
            {"reasons": list(screened.reasons), "calls_remaining": calls_remaining},
        )
        await send_complete(
            BLOCKED_INPUT_ANSWER,
            steps=[AgentStep(stage="guardrails", detail=_blocked_detail(screened.reasons))],
        )
        return
    safe_question, social_response = prepare_conversational_message(screened.text)
    if social_response is not None:
        _audit_request(
            websocket,
            settings,
            VISITOR,
            "resume_chat",
            "social_response",
            {"calls_remaining": calls_remaining},
        )
        await send_complete(
            social_response,
            cached=True,
            cache_type="social",
        )
        return

    deferral = personal_topic_response(safe_question)
    if deferral is not None:
        _audit_request(
            websocket,
            settings,
            VISITOR,
            "resume_chat",
            "personal_topic_deferred",
            {"calls_remaining": calls_remaining},
        )
        await send_complete(deferral, cached=True, cache_type="deferral")
        return

    faq = _faq_answer(safe_question)
    if faq is not None:
        # Stored answer: no model call, so the visitor keeps this question.
        _release_session_call(websocket.session, session_id)
        calls_remaining += 1
        _audit_request(websocket, settings, VISITOR, "resume_chat", "faq_answered")
        await send_complete(
            faq[0],
            sources=faq[1],
            cached=True,
            cache_type="faq",
            steps=[AgentStep(stage="cache", detail=faq[2])],
        )
        return

    if is_conversation_summary_request(safe_question):
        answer, sources = await _async_conversation_summary(session_id)
        _audit_request(
            websocket,
            settings,
            VISITOR,
            "resume_chat",
            "conversation_summarized",
            {"source_count": len(sources), "calls_remaining": calls_remaining},
        )
        await send_complete(
            answer,
            sources=sources,
            cached=True,
            cache_type="summary",
        )
        return

    missing = [
        name
        for name, value in (
            ("OPENROUTER_LLM_API_KEY", settings.openrouter_llm_api_key),
            ("OPENROUTER_EMBEDDING_API_KEY", settings.openrouter_embedding_api_key),
        )
        if not value
    ]
    if missing:
        _audit_request(
            websocket,
            settings,
            VISITOR,
            "resume_chat",
            "model_not_configured",
            {"missing_settings": missing},
        )
        await websocket.send_json(
            {
                "type": "error",
                "message": f"Chat is not configured. Set: {', '.join(missing)}.",
                "calls_remaining": calls_remaining,
            }
        )
        await websocket.close(code=1011)
        return

    # Produce the turn to the chat.requests log keyed by session id; the
    # partition's consumer runs the agent and streams events back on `reply`.
    job = ChatJob(
        connection=websocket,
        settings=settings,
        session_id=session_id,
        question=safe_question,
        calls_remaining=calls_remaining,
        redactions=screened.redactions,
        reply=asyncio.Queue(),
    )
    try:
        record, ahead = await chat_broker.produce(session_id, job)
    except QueueFullError:
        _audit_request(websocket, settings, VISITOR, "resume_chat", "queue_full")
        _release_session_call(websocket.session, session_id)
        calls_remaining += 1
        await websocket.send_json(
            {
                "type": "error",
                "message": overload_message(settings),
                "code": "overloaded",
                "retry_after": settings.overload_retry_after_seconds,
                "calls_remaining": calls_remaining,
            }
        )
        await websocket.close(code=1013)
        return
    await websocket.send_json(
        ChatStreamQueued(
            position=ahead, partition=record.partition, offset=record.offset
        ).model_dump()
    )
    while True:
        event = await job.reply.get()
        close_code = event.pop("close_code", None)
        if event.get("type") == "complete":
            # Recorded even if the visitor closed the tab before it arrived.
            await run_in_threadpool(
                _record_chat_turn,
                settings,
                session_id,
                request.question,
                str(event.get("answer", "")),
                event.get("sources"),
                event.get("cache_type"),
            )
        try:
            await websocket.send_json(event)
        except (WebSocketDisconnect, RuntimeError):
            return
        if event.get("type") in {"complete", "error"}:
            if close_code:
                await websocket.close(code=close_code)
            return


@dataclass
class ChatJob:
    connection: HTTPConnection
    settings: Settings
    session_id: str
    question: str
    calls_remaining: int
    redactions: dict[str, int]
    reply: "asyncio.Queue[dict[str, Any]]"


def _blocked_detail(reasons: Sequence[str]) -> str:
    labels = {
        "sql_injection": "SQL-injection pattern",
        "jailbreak": "prompt-injection / jailbreak pattern",
    }
    found = sorted({labels.get(reason.split(":")[0], reason) for reason in reasons})
    return (
        "This message looks like an attempt to change how the assistant works ("
        + ", ".join(found)
        + "), so it was set aside."
    )


async def _handle_chat_record(record: Record) -> None:
    job: ChatJob = record.value
    try:
        await _run_chat_job(job)
    except Exception:
        logger.exception("Chat job failed")
        await job.reply.put(
            {
                "type": "error",
                "message": "Resume chat hit an unexpected error; please try again.",
                "calls_remaining": job.calls_remaining,
                "close_code": 1011,
            }
        )


async def _run_chat_job(job: ChatJob) -> None:
    settings = job.settings
    connection = job.connection
    calls_remaining = job.calls_remaining
    safe_question = job.question
    steps: list[AgentStep] = []
    model_streamed = False  # set once the model's own tokens have been sent

    async def step(stage: str, detail: str) -> None:
        item = AgentStep(stage=stage, detail=detail)
        steps.append(item)
        await job.reply.put({"type": "step", **item.model_dump()})

    async def complete(
        answer: str,
        sources: list[dict[str, Any]] | None = None,
        cached: bool = False,
        cache_type: str | None = None,
    ) -> None:
        if not model_streamed:  # cache hits and refusals: stream them too
            await _stream_text(job.reply.put, answer)
        await job.reply.put(
            ChatStreamComplete(
                answer=answer,
                sources=sources or [],
                cached=cached,
                cache_type=cache_type,
                calls_remaining=calls_remaining,
                steps=steps,
            ).model_dump()
        )

    async def fail(message: str, close_code: int) -> None:
        await job.reply.put(
            {
                "type": "error",
                "message": message,
                "calls_remaining": calls_remaining,
                "close_code": close_code,
            }
        )

    redacted = ", ".join(f"{count} {kind.replace('_', ' ')}" for kind, count in job.redactions.items())
    await step(
        "guardrails",
        f"Checked your message and removed {redacted} to keep it private."
        if redacted
        else "Checked your message: all clear.",
    )
    try:
        embeddings = OpenRouterEmbeddings(
            api_key=settings.openrouter_embedding_api_key,
            model=settings.embedding_model,
            site_url=settings.public_base_url,
            site_name="Priyojit Chakraborty Resume",
            dimension=settings.embedding_dimension,
            max_retries=settings.embedding_max_retries,
            cache_ttl_seconds=settings.embedding_cache_ttl_seconds,
        )
        await run_in_threadpool(sync_resume_index, settings)
        query_vector = await run_in_threadpool(embeddings.embed_query, safe_question)
        retriever = HybridRetriever(settings, embeddings)
        previous_question = await _async_session_previous_question(job.session_id)
        decision = await run_in_threadpool(
            assess_relevance,
            retriever,
            safe_question,
            query_vector,
            previous_question,
        )
        if not decision.related:
            await step(
                "scope",
                "This doesn't look like a question about Priyojit's resume.",
            )
            _audit_request(
                connection,
                settings,
                VISITOR,
                "resume_chat",
                "out_of_scope_refused",
                {
                    "calls_remaining": calls_remaining,
                    "max_similarity": round(decision.max_similarity, 4),
                },
            )
            await complete(OUT_OF_SCOPE_ANSWER)
            return
        await step(
            "scope",
            "Read this as a follow-up to your previous question."
            if decision.contextual
            else "This is a question about Priyojit's resume.",
        )

        cache_key = normalize_question(safe_question)
        if not decision.contextual:
            ANSWER_CACHE.ttl_seconds = settings.answer_cache_ttl_seconds
            exact_hit = ANSWER_CACHE.get(cache_key)
            if exact_hit is not None:
                await step("cache", "This was asked recently, so here's the answer straight away.")
                _audit_request(
                    connection, settings, VISITOR, "resume_chat", "answer_cache_hit",
                    {"calls_remaining": calls_remaining},
                )
                await complete(exact_hit[0], exact_hit[1], cached=True, cache_type="ttl")
                return

        cache = SemanticAnswerCache(settings)
        cache_hit = (
            None
            if decision.contextual
            else await run_in_threadpool(cache.lookup, query_vector)
        )
        if cache_hit is not None:
            cached_answer, cached_sources = cache_hit
            await step("cache", "A similar question was answered earlier, so here's that answer straight away.")
            ANSWER_CACHE.set(cache_key, (cached_answer, cached_sources))
            _audit_request(
                connection,
                settings,
                VISITOR,
                "resume_chat",
                "semantic_cache_hit",
                {"calls_remaining": calls_remaining},
            )
            await complete(cached_answer, cached_sources, cached=True, cache_type="semantic")
            return

        if not await run_in_threadpool(
            reserve_daily_call,
            settings.database_url,
            settings.openrouter_daily_max_calls,
        ):
            mark_provider_exhausted()
            _audit_request(
                connection, settings, VISITOR, "resume_chat", "daily_model_limit_exceeded"
            )
            await fail(daily_limit_message(), 1008)
            return

        agent = _get_resume_agent(settings, embeddings)
        _touch_thread(agent, job.session_id, settings.max_conversation_sessions)
        config = {"configurable": {"thread_id": job.session_id}}
        drafting_announced = False
        async for mode, payload in agent.astream(
            {"messages": [{"role": "user", "content": agent_question(safe_question)}]},
            config=config,
            context=ResumeAgentContext(principal=VISITOR),
            stream_mode=["messages", "updates"],
        ):
            if mode == "updates":
                for detail in _agent_update_steps(payload):
                    await step(*detail)
                continue
            message_chunk, _metadata = payload
            if getattr(message_chunk, "type", None) not in {"AIMessageChunk", "ai"}:
                continue
            text = _chunk_text(getattr(message_chunk, "content", None))
            if text:
                if not drafting_announced:
                    drafting_announced = True
                    await step("draft", "Writing the answer from what the resume says.")
                model_streamed = True
                await job.reply.put(ChatStreamToken(text=text).model_dump())

        state = await agent.aget_state(config)
        answer, sources = _extract_agent_answer(state.values.get("messages", []))
        if sources:
            pages = sorted({int(source["page"]) for source in sources})
            await step(
                "verify",
                f"Double-checked every point against the resume ({_page_phrase(pages)}).",
            )
        elif answer.endswith(PROFILE_NOTE_FOOTER):
            await step("verify", PROFILE_FAQ_STEP)
        else:
            await step(
                "verify",
                "Couldn't back this up with the resume, so I won't guess.",
            )
        if sources and not decision.contextual:
            ANSWER_CACHE.set(cache_key, (answer, sources))
            await run_in_threadpool(
                cache.store,
                safe_question,
                answer,
                query_vector,
                sources,
            )
        _audit_request(
            connection,
            settings,
            VISITOR,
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
        await complete(answer, sources)
    except (
        httpx.HTTPError,
        requests.RequestException,
        psycopg.Error,
        APIError,
        BotoCoreError,
        EmbeddingResponseError,
    ) as error:
        _audit_request(
            connection,
            settings,
            VISITOR,
            "resume_chat",
            "service_error",
            {"error_type": type(error).__name__},
        )
        await fail(_service_error_message(error), 1011)
    except EmbeddingConfigurationError as error:
        await fail(str(error), 1011)


def _service_error_message(error: Exception) -> str:
    if is_daily_limit_error(error):
        mark_provider_exhausted()  # shut the chatbot down for the rest of the day
        return daily_limit_message()
    return (
        "Resume chat is temporarily unavailable; check the configured model and "
        "database services."
    )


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


def _agent_update_steps(payload: Any) -> list[tuple[str, str]]:
    """Turn LangGraph node updates into user-facing thought-process steps."""
    steps: list[tuple[str, str]] = []
    if not isinstance(payload, dict):
        return steps
    for update in payload.values():
        if not isinstance(update, dict):
            continue
        for message in update.get("messages", None) or []:
            for call in getattr(message, "tool_calls", None) or []:
                query = str((call.get("args") or {}).get("query", "")).strip()
                steps.append(
                    (
                        "search",
                        f"Looking through Priyojit's resume for “{query[:120]}”."
                        if query
                        else "Looking through Priyojit's resume.",
                    )
                )
            if getattr(message, "type", None) == "tool":
                content = _chunk_text(getattr(message, "content", None))
                found = TOOL_SOURCE_PATTERN.findall(content)
                if found:
                    pages = sorted({int(page) for _, page in found})
                    count = len(found)
                    noun = "section" if count == 1 else "sections"
                    steps.append(
                        ("evidence", f"Found {count} relevant {noun} on {_page_phrase(pages)}.")
                    )
                elif "limit" in content.casefold():
                    steps.append(("search", "Already have what I need from the resume."))
                else:
                    steps.append(("evidence", "The resume doesn't seem to cover this."))
    return steps


chat_broker = MessageBroker(
    topic="chat.requests",
    handler=_handle_chat_record,
    partitions=session_settings.chat_queue_partitions,
    max_queued_per_partition=session_settings.chat_queue_capacity,
)


@app.get("/api/queue", include_in_schema=False)
def queue_stats() -> dict[str, Any]:
    return chat_broker.stats()
