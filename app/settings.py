from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# The only hosts the IP location data may be downloaded from, redirects
# included (app.geoip). Kept in code on purpose: it checks GEOIP_DOWNLOAD_URL,
# so a typo or a changed setting can't point the server somewhere else.
GEOIP_ALLOWED_HOSTS = frozenset({"download.db-ip.com"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # No credentials in code: the real URL comes from DATABASE_URL (.env
    # locally, Render's environment in production).
    database_url: str = "postgresql://localhost:5432/resume"
    llm_provider: Literal["openrouter"] = "openrouter"
    # Up to three OpenRouter keys; every request (chat and embeddings) goes to
    # the key with the most free requests left today.
    openrouter_api_key_1: str = ""
    openrouter_api_key_2: str = ""
    openrouter_api_key_3: str = ""
    # OpenRouter's free tier: requests per key per UTC day (chat + embeddings).
    openrouter_key_daily_requests: int = Field(default=50, gt=0)
    # OpenRouter's free tier also allows 20 requests a minute per key; the key
    # pool never sends a key over it (requests wait for a free slot instead).
    openrouter_key_requests_per_minute: int = Field(default=20, gt=0)
    # Read each key's real count from OpenRouter's /api/v1/key now and then.
    openrouter_key_usage_sync: bool = True
    openrouter_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    openrouter_provider_only: str = "nvidia"
    openrouter_allow_fallbacks: bool = False
    # Backup free chat models (comma-separated, tried in order) for when the
    # main model fails or its provider is down. OpenRouter switches on its
    # own; with backups set, OPENROUTER_PROVIDER_ONLY is not sent (it would
    # pin the backups to that provider too). Empty: the main model only.
    openrouter_fallback_models: str = (
        "nvidia/nemotron-3.5-super-vl:free,google/gemma-4-26b-a4b-it:free"
    )
    # Fit the whole model chain (main + backups), so a backup never gets a
    # request above its limits: the smallest maximum output and context,
    # google/gemma-4-26b-a4b-it:free's (32,768 out, 262,144 context). The
    # main model allows 65,536 / 1,000,000. Answers are short; this is ample.
    openrouter_max_tokens: int = Field(default=32768, gt=0)
    openrouter_context_tokens: int = Field(default=262144, gt=0)
    openrouter_reasoning_effort: Literal[
        "xhigh", "high", "medium", "low", "minimal"
    ] = "low"
    openrouter_max_retries: int = Field(default=1, ge=0)
    openrouter_timeout_seconds: float = Field(default=90.0, gt=0)
    # Site-wide cap on OpenRouter requests per UTC day, on top of the per-key
    # cap (3 keys x 50 = 150).
    openrouter_daily_max_calls: int = Field(default=150, gt=0)
    # Typical OpenRouter requests per answered question (embedding + 2 chat
    # turns); used to size a new session's question allowance.
    openrouter_requests_per_question: int = Field(default=2, ge=1, le=20)
    # Agent attempts per question: the first draft, plus revisions when a draft
    # fails citation checks (2 = one retry). Each extra attempt costs model
    # calls.
    agent_max_iterations: int = Field(default=2, ge=1, le=3)
    # Retries (tenacity) for transient failures: connection drops, 5xx, a
    # moment when every key is rate-limited. Never for the daily limit. 1 = no
    # retry.
    model_retry_attempts: int = Field(default=2, ge=1, le=4)
    tool_retry_attempts: int = Field(default=2, ge=1, le=4)
    audit_retention_days: int = Field(default=180, gt=0)
    # Database size refresh (app.db_refresh): at this size (0.4 GB; Neon's free
    # plan stops at 0.5 GB) log rows older than the kept days are deleted.
    db_refresh_at_bytes: int = Field(default=400_000_000, gt=0)
    db_refresh_keep_days: int = Field(default=30, gt=0)
    # How often the size is checked (hours).
    db_refresh_check_hours: int = Field(default=6, ge=1, le=168)
    # Visitor locations (app.geoip, app.visitors): the DB-IP monthly file,
    # checked every few hours and reloaded when the loaded month is this many
    # days old.
    geoip_download_url: str = (
        "https://download.db-ip.com/free/dbip-city-lite-{month}.csv.gz"
    )
    # Stop a download past this size (the real file is about 85 MB).
    geoip_download_max_bytes: int = Field(
        default=200_000_000, ge=10_000_000, le=1_000_000_000
    )
    geoip_refresh_after_days: int = Field(default=35, ge=1, le=365)
    geoip_check_hours: int = Field(default=24, ge=1, le=168)
    # The admin panel's "top N" places, and how many same-day reloads may still
    # fill in a place that was missing.
    visitor_top_locations: int = Field(default=10, ge=1, le=100)
    visitor_place_retries: int = Field(default=3, ge=0, le=20)
    # "Page not found" / "Not allowed" pages (app.stop_page): seconds before
    # Bruno walks the visitor to the home page.
    stop_page_redirect_seconds: int = Field(default=10, ge=3, le=60)
    embedding_model: str = "nvidia/nemotron-3.5-embed-1b:free"
    embedding_dimension: int = Field(default=2048, ge=2048, le=2048)
    embedding_max_retries: int = Field(default=2, ge=0, le=5)
    resume_relevance_threshold: float = Field(default=0.12, ge=0.0, le=1.0)
    session_secret: str = ""
    # Secure by default. Chrome, Edge and Firefox keep Secure cookies on
    # http://localhost and http://127.0.0.1 too; Safari doesn't (set false
    # there).
    session_cookie_secure: bool = True
    semantic_cache_similarity_threshold: float = Field(
        default=0.96, ge=0.0, le=1.0
    )
    semantic_cache_ttl_hours: int = Field(default=72, gt=0)
    # In-process TTL caches in front of the paid/quota-limited services.
    embedding_cache_ttl_seconds: int = Field(default=86_400, ge=0)
    answer_cache_ttl_seconds: int = Field(default=3_600, ge=0)
    # Most questions a session may ask; a new session gets fewer when the day's
    # remaining requests would not cover that many (but always at least one).
    session_question_limit: int = Field(default=10, gt=0)
    # Admin panel at /admin. Disabled unless both are set. The password is
    # stored only as a PBKDF2 hash: `uv run python -m
    # scripts.set_admin_password`.
    admin_username: str = ""
    admin_password_hash: str = ""
    # The resume PDF is about 100 KB; 5 MB leaves room without inviting abuse.
    admin_max_upload_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    # Small-host protection (Render free tier = 512 MB): refuse new expensive
    # work with HTTP 429 above this resident-memory level; bound concurrent
    # agent runs.
    memory_soft_limit_mb: int = Field(default=420, gt=64)
    overload_retry_after_seconds: int = Field(default=30, gt=0)
    chat_queue_partitions: int = Field(default=2, ge=1, le=16)
    # Worker threads for blocking work (DB calls, agent runs, PDF parsing). The
    # library default is 40; at most chat_queue_partitions agent runs happen at
    # once, so 12 leaves plenty of headroom while each idle thread (and its
    # memory arena on Linux) no longer counts against the 512 MB limit.
    worker_threads: int = Field(default=12, ge=4, le=64)
    # Render's free plan sleeps after 15 idle minutes: the app pings its own
    # public URL (RENDER_EXTERNAL_URL) this often to stay awake
    # (app/keep_awake.py).
    keep_awake_enabled: bool = True
    keep_awake_interval_seconds: int = Field(default=600, ge=60, le=840)
    chat_queue_capacity: int = Field(default=10, ge=1, le=200)
    max_conversation_sessions: int = Field(default=200, ge=10)
    # Contact form: stored in PostgreSQL; emailed to CONTACT_NOTIFY_TO when
    # SMTP is set.
    contact_retention_days: int = Field(default=365, gt=0)
    # Admin chat history: only the newest N visitor conversations are kept (0 =
    # off).
    chat_log_max_conversations: int = Field(default=60, ge=0, le=500)
    # Newest thumbs up/down votes kept (app.feedback); not pruned with the
    # chats.
    feedback_max_rows: int = Field(default=1000, ge=0, le=20000)
    contact_notify_to: str = ""
    smtp_host: str = ""
    smtp_port: int = Field(default=587, gt=0)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # LLM-as-judge for the golden evaluation (defaults to the chat model).
    judge_model: str = ""
    judge_pass_threshold: int = Field(default=8, ge=1, le=10)
    s3_bucket: str = ""
    s3_region: str = Field(
        default="us-east-1",
        validation_alias=AliasChoices("S3_REGION", "AWS_REGION"),
    )
    # Custom S3-compatible endpoint (Neon storage, MinIO, R2...). Empty = AWS
    # S3.
    s3_endpoint_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "S3_ENDPOINT_URL", "AWS_ENDPOINT_URL_S3"
        ),
    )
    s3_object_key: str = "resumes/Priyojit_Chakraborty_Resume.pdf"
    s3_presign_expiry_seconds: int = Field(default=300, gt=0, le=604800)
    # auto: presigned S3 URL when a live HeadObject check passes, otherwise the
    # app streams the bundled PDF; s3: always presign; local: always stream
    # from the app.
    resume_pdf_delivery: Literal["auto", "s3", "local"] = "auto"
    # Rebuild the index automatically when the resume PDF's SHA-256 changes.
    auto_reindex: bool = True
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_session_token: str = ""
    public_base_url: str = "http://localhost:8000"
    # Extra origins allowed to *read* the public JSON API from a browser (exact
    # origins such as https://example.com; no wildcards). Default: same-origin
    # only.
    cors_allowed_origins: list[str] = Field(default_factory=list)
    # The chat WebSocket accepts only PUBLIC_BASE_URL's origin, plus these
    # exact origins (e.g. a custom domain). Nothing else, whatever the Host
    # header says.
    websocket_allowed_origins: list[str] = Field(default_factory=list)
    # A chat session idle this long (no question asked, or a WebSocket open
    # with no message) is ended: its conversation memory is dropped and the
    # next visit starts a new session.
    session_idle_timeout_seconds: int = Field(default=900, ge=30, le=86_400)
    # With the chat open and no reply for this long, the assistant's avatar
    # knocks on the screen ("where are you?") and then snoozes.
    chat_nudge_seconds: int = Field(default=120, ge=15, le=3_600)
    # Question input rules (checked on the server and shown live under the
    # input).
    question_min_characters: int = Field(
        default=3, ge=1, le=50
    )  # spaces don't count
    question_max_words: int = Field(default=100, ge=5, le=1000)
    question_max_characters: int = Field(default=500, ge=50, le=4000)
    # true: search engines may index the home page only; false: nothing is
    # indexed.
    allow_search_indexing: bool = True
    # Google Search Console's HTML-tag verification token (the content of its
    # <meta name="google-site-verification">), so the site can be verified and
    # its search rankings seen there. Empty: no tag.
    google_site_verification: str = Field(
        default="", pattern=r"^[A-Za-z0-9_-]{0,100}$"
    )
    # Or Search Console's HTML-file method: the file name it gives (for example
    # google0123456789abcdef.html), served at /<that name> with its one line.
    google_site_verification_file: str = Field(
        default="", pattern=r"^(google[0-9a-f]{16}\.html)?$"
    )

    @property
    def openrouter_api_keys(self) -> list[str]:
        """Distinct keys for chat and embeddings, in order
        (OPENROUTER_API_KEY_1..3).
        """
        pool = [
            self.openrouter_api_key_1,
            self.openrouter_api_key_2,
            self.openrouter_api_key_3,
        ]
        keys: list[str] = []
        for key in (item.strip() for item in pool):
            if key and key not in keys:
                keys.append(key)
        return keys

    @field_validator("geoip_download_url")
    @classmethod
    def _validate_geoip_url(cls, url: str) -> str:
        """https on an allowed host only (GEOIP_ALLOWED_HOSTS), with a
        ``{month}`` placeholder (YYYY-MM) and nothing else to fill."""
        from urllib.parse import urlsplit

        url = url.strip()
        parts = urlsplit(url)
        if parts.scheme != "https" or "{month}" not in url:
            raise ValueError(
                "GEOIP_DOWNLOAD_URL must be an https URL containing {month}."
            )
        if (
            parts.hostname not in GEOIP_ALLOWED_HOSTS
            or parts.username
            or parts.port not in (None, 443)
        ):
            raise ValueError(
                "GEOIP_DOWNLOAD_URL must be on "
                f"{', '.join(sorted(GEOIP_ALLOWED_HOSTS))} (port 443)."
            )
        try:
            url.format(month="2026-01")
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(
                "GEOIP_DOWNLOAD_URL may only use the {month} placeholder."
            ) from error
        return url

    @field_validator("cors_allowed_origins", "websocket_allowed_origins")
    @classmethod
    def _validate_cors_origins(cls, origins: list[str]) -> list[str]:
        from urllib.parse import urlsplit

        cleaned: list[str] = []
        for origin in origins:
            parts = urlsplit(origin.strip())
            local = parts.hostname in {"localhost", "127.0.0.1"}
            if (
                "*" in origin
                or parts.scheme
                not in ({"https", "http"} if local else {"https"})
                or not parts.netloc
                or parts.path not in {"", "/"}
                or parts.query
                or parts.fragment
            ):
                raise ValueError(
                    f"Invalid CORS origin {origin!r}: use an exact "
                    "https://host[:port] origin."
                )
            cleaned.append(f"{parts.scheme}://{parts.netloc}".casefold())
        return cleaned

    resume_pdf_path: Path = (
        PROJECT_ROOT / "Priyojit_Chakraborty_5_5_Yr_Sr_AI_Engineer.pdf"
    )
