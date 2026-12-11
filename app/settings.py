from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql://resume:resume@localhost:5432/resume"
    llm_provider: Literal["openrouter"] = "openrouter"
    openrouter_llm_api_key: str = ""
    openrouter_embedding_api_key: str = ""
    openrouter_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"
    openrouter_provider_only: str = "nvidia"
    openrouter_allow_fallbacks: bool = False
    openrouter_max_tokens: int = Field(default=65536, gt=0)
    openrouter_context_tokens: int = Field(default=1000000, gt=0)
    openrouter_reasoning_effort: Literal[
        "xhigh", "high", "medium", "low", "minimal"
    ] = "low"
    openrouter_max_retries: int = Field(default=1, ge=0)
    openrouter_timeout_seconds: float = Field(default=90.0, gt=0)
    openrouter_daily_max_calls: int = Field(default=50, gt=0)
    audit_retention_days: int = Field(default=180, gt=0)
    embedding_model: str = "nvidia/nemotron-3.5-embed-1b:free"
    embedding_dimension: int = Field(default=2048, ge=2048, le=2048)
    embedding_max_retries: int = Field(default=2, ge=0, le=5)
    resume_relevance_threshold: float = Field(default=0.12, ge=0.0, le=1.0)
    session_secret: str = ""
    session_cookie_secure: bool = False
    semantic_cache_similarity_threshold: float = Field(default=0.96, ge=0.0, le=1.0)
    semantic_cache_ttl_hours: int = Field(default=72, gt=0)
    # In-process TTL caches in front of the paid/quota-limited services.
    embedding_cache_ttl_seconds: int = Field(default=86_400, ge=0)
    answer_cache_ttl_seconds: int = Field(default=3_600, ge=0)
    session_question_limit: int = Field(default=5, gt=0)
    # Admin panel at /admin. Disabled unless both are set. The password is stored
    # only as a PBKDF2 hash: `uv run python -m scripts.set_admin_password`.
    admin_username: str = ""
    admin_password_hash: str = ""
    admin_max_upload_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    # Small-host protection (Render free tier = 512 MB): refuse new expensive work
    # with HTTP 429 above this resident-memory level; bound concurrent agent runs.
    memory_soft_limit_mb: int = Field(default=420, gt=64)
    overload_retry_after_seconds: int = Field(default=30, gt=0)
    chat_queue_partitions: int = Field(default=2, ge=1, le=16)
    # Worker threads for blocking work (DB calls, agent runs, PDF parsing).
    # The library default is 40; at most chat_queue_partitions agent runs happen
    # at once, so 12 leaves plenty of headroom while each idle thread (and its
    # memory arena on Linux) no longer counts against the 512 MB limit.
    worker_threads: int = Field(default=12, ge=4, le=64)
    chat_queue_capacity: int = Field(default=10, ge=1, le=200)
    max_conversation_sessions: int = Field(default=200, ge=10)
    # Contact form: stored in PostgreSQL; emailed to CONTACT_NOTIFY_TO when SMTP is set.
    contact_retention_days: int = Field(default=365, gt=0)
    # Admin chat history: only the newest N visitor conversations are kept (0 = off).
    chat_log_max_conversations: int = Field(default=50, ge=0, le=500)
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
    # Custom S3-compatible endpoint (Neon storage, MinIO, R2...). Empty = AWS S3.
    s3_endpoint_url: str = Field(
        default="",
        validation_alias=AliasChoices("S3_ENDPOINT_URL", "AWS_ENDPOINT_URL_S3"),
    )
    s3_object_key: str = "resumes/Priyojit_Chakraborty_Resume.pdf"
    s3_presign_expiry_seconds: int = Field(default=300, gt=0, le=604800)
    # auto: presigned S3 URL when a live HeadObject check passes, otherwise the app
    # streams the bundled PDF; s3: always presign; local: always stream from the app.
    resume_pdf_delivery: Literal["auto", "s3", "local"] = "auto"
    # Rebuild the index automatically when the resume PDF's SHA-256 changes.
    auto_reindex: bool = True
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_session_token: str = ""
    public_base_url: str = "http://localhost:8000"
    # Extra origins allowed to *read* the public JSON API from a browser (exact
    # origins such as https://example.com; no wildcards). Default: same-origin only.
    cors_allowed_origins: list[str] = Field(default_factory=list)
    # true: search engines may index the home page only; false: nothing is indexed.
    allow_search_indexing: bool = True

    @field_validator("cors_allowed_origins")
    @classmethod
    def _validate_cors_origins(cls, origins: list[str]) -> list[str]:
        from urllib.parse import urlsplit

        cleaned: list[str] = []
        for origin in origins:
            parts = urlsplit(origin.strip())
            local = parts.hostname in {"localhost", "127.0.0.1"}
            if (
                "*" in origin
                or parts.scheme not in ({"https", "http"} if local else {"https"})
                or not parts.netloc
                or parts.path not in {"", "/"}
                or parts.query
                or parts.fragment
            ):
                raise ValueError(
                    f"Invalid CORS origin {origin!r}: use an exact https://host[:port] origin."
                )
            cleaned.append(f"{parts.scheme}://{parts.netloc}".casefold())
        return cleaned
    resume_pdf_path: Path = (
        PROJECT_ROOT / "Priyojit_Chakraborty_5_5_Yr_Sr_AI_Engineer.pdf"
    )
