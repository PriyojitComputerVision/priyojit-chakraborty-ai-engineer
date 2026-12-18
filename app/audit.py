import hashlib
import logging
from typing import Any

from app.access_control import Principal
from app.database import write_audit_event
from app.settings import Settings

logger = logging.getLogger("resume.audit")


def record_audit_event(
    settings: Settings,
    principal: Principal,
    session_id: str | None,
    action: str,
    outcome: str,
    details: dict[str, Any] | None = None,
) -> None:
    session_digest = (
        hashlib.sha256(session_id.encode("utf-8")).hexdigest()
        if session_id
        else None
    )
    event_details = details or {}
    logger.info(
        "resume audit event",
        extra={
            "audit_actor": principal.subject,
            "audit_session": session_digest,
            "audit_action": action,
            "audit_outcome": outcome,
            "audit_details": event_details,
        },
    )
    write_audit_event(
        settings.database_url,
        principal.subject,
        session_digest,
        action,
        outcome,
        event_details,
        settings.audit_retention_days,
    )
