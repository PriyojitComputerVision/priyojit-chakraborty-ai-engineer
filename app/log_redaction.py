"""Scrub personal data and secrets from every log line before it is written.

Applied by ``configure_logging`` to the root handler, which also receives
uvicorn's server and access logs, so messages, arguments and tracebacks are all
cleaned in one place. Redaction is a safety net: code should still avoid
logging personal data in the first place.
"""

import ipaddress
import logging
import re

# Order matters: credentials inside URLs before bare emails, etc.
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # scheme://user:password@host  (database URLs, presigned endpoints)
    (
        re.compile(
            r"(?P<scheme>[a-z][a-z0-9+.-]*://)[^\s/@:]+:[^\s/@]+@",
            re.IGNORECASE,
        ),
        r"\g<scheme>[redacted]@",
    ),
    # Bearer / Basic auth headers
    (
        re.compile(
            r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE
        ),
        r"\1 [redacted]",
    ),
    # Signed-URL and secret query parameters
    (
        re.compile(
            r"(?P<key>[?&](?:X-Amz-(?:Signature|Credential|Security-Token)|"
            r"key|token|api[_-]?key|access[_-]?token|password|secret|sig|"
            r"signature)=)[^&\s\"']+",
            re.IGNORECASE,
        ),
        r"\g<key>[redacted]",
    ),
    # key=value / key: value secrets in free text
    (
        re.compile(
            r"(?P<key>\b(?:password|passwd|secret|api[_-]?key|access[_-]?key"
            r"(?:[_-]?id)?|secret[_-]?access[_-]?key|session[_-]?secret|"
            r"token)\b\s*[=:]\s*)(?P<quote>[\"']?)[^\s\"',;]+",
            re.IGNORECASE,
        ),
        r"\g<key>\g<quote>[redacted]",
    ),
    # Provider API keys and AWS access key ids
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "[redacted-key]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[redacted-key]"),
    # Password hashes (pbkdf2_sha256$iterations$salt$hash)
    (
        re.compile(r"pbkdf2_[a-z0-9]+\$[^\s\"']+", re.IGNORECASE),
        "[redacted-hash]",
    ),
    # Email addresses
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
    # Phone numbers: +country code, or 10+ digits with optional separators
    (re.compile(r"(?<![\w.])\+\d[\d\s().-]{8,}\d(?![\w.])"), "[phone]"),
    (re.compile(r"(?<![\w.:/-])\d{10,13}(?![\w.])"), "[phone]"),
)

_IPV4 = re.compile(
    r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])"
)


def _mask_ipv4(match: re.Match[str]) -> str:
    text = match.group(0)
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return text
    if address.is_loopback or address.is_unspecified:
        return text  # 127.0.0.1 / 0.0.0.0: server addresses, not visitors
    return ".".join(text.split(".")[:3]) + ".0"


def redact(text: str) -> str:
    """Return ``text`` with secrets and personal data masked."""
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return _IPV4.sub(_mask_ipv4, text)


class RedactingFormatter(logging.Formatter):
    """A Formatter whose output (message, arguments, traceback) is redacted."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))
