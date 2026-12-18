"""Contact-form storage and owner notification.

Messages are stored in PostgreSQL (`contact_messages`) so nothing is lost, and,
when SMTP settings are configured, the owner also gets an email notification.
Read them with `uv run python -m scripts.list_contacts`.
"""

import logging
import smtplib
import threading
from email.message import EmailMessage
from typing import Any

import psycopg
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.guardrails import strip_invisible
from app.settings import Settings
from app.sql_guard import guarded_execute, maintenance_session

logger = logging.getLogger(__name__)

CONTACT_LIMIT_PER_SESSION = 3


class ContactRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    email: str = Field(
        max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$"
    )
    message: str = Field(min_length=5, max_length=2000)
    company: str = Field(default="", max_length=0)  # honeypot: bots fill it in

    @field_validator("name", "message")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = strip_invisible(value).strip()
        if not cleaned:
            raise ValueError("Field must contain visible text.")
        return cleaned


def ensure_contact_table(database_url: str) -> None:
    with maintenance_session(), psycopg.connect(database_url) as connection:
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS contact_messages (
                id BIGSERIAL PRIMARY KEY,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                message TEXT NOT NULL,
                session_digest TEXT,
                notified BOOLEAN NOT NULL DEFAULT false
            )
            """,
        )
        guarded_execute(
            connection,
            """
            CREATE INDEX IF NOT EXISTS contact_messages_created_at_idx
            ON contact_messages (created_at DESC)
            """,
        )


def store_contact_message(
    settings: Settings, request: ContactRequest, session_digest: str | None
) -> int:
    with psycopg.connect(settings.database_url) as connection:
        row = guarded_execute(
            connection,
            """
            INSERT INTO contact_messages (name, email, message, session_digest)
            VALUES (%s, %s, %s, %s)
            RETURNING id
            """,
            (request.name, request.email, request.message, session_digest),
        ).fetchone()
        guarded_execute(
            connection,
            """
            DELETE FROM contact_messages
            WHERE created_at < now() - (%s * interval '1 day')
            """,
            (settings.contact_retention_days,),
        )
    return int(row[0])


def list_contact_messages(
    settings: Settings, limit: int = 50
) -> list[dict[str, Any]]:
    with psycopg.connect(settings.database_url) as connection:
        rows = guarded_execute(
            connection,
            """
            SELECT id, created_at, name, email, message, notified
            FROM contact_messages ORDER BY created_at DESC LIMIT %s
            """,
            (limit,),
        ).fetchall()
    keys = ("id", "created_at", "name", "email", "message", "notified")
    return [dict(zip(keys, row, strict=True)) for row in rows]


def smtp_configured(settings: Settings) -> bool:
    return bool(settings.smtp_host and settings.contact_notify_to)


def _send_notification(
    settings: Settings, message_id: int, request: ContactRequest
) -> None:
    email = EmailMessage()
    email["Subject"] = f"Portfolio enquiry from {request.name}"
    email["From"] = (
        settings.smtp_from
        or settings.smtp_username
        or settings.contact_notify_to
    )
    email["To"] = settings.contact_notify_to
    email["Reply-To"] = request.email
    email.set_content(
        f"Name: {request.name}\nEmail: {request.email}\n\n{request.message}\n"
    )
    try:
        with smtplib.SMTP(
            settings.smtp_host, settings.smtp_port, timeout=20
        ) as smtp:
            smtp.starttls()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(email)
        with psycopg.connect(settings.database_url) as connection:
            guarded_execute(
                connection,
                "UPDATE contact_messages SET notified = true WHERE id = %s",
                (message_id,),
            )
    except (OSError, smtplib.SMTPException, psycopg.Error):
        logger.exception(
            "Contact message %s stored but email notification failed.",
            message_id,
        )


def notify_owner_async(
    settings: Settings, message_id: int, request: ContactRequest
) -> None:
    if not smtp_configured(settings):
        return
    threading.Thread(
        target=_send_notification,
        args=(settings, message_id, request),
        daemon=True,
        name=f"contact-notify-{message_id}",
    ).start()
