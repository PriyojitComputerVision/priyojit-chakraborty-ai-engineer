"""Certificates shown on the portfolio, managed from the admin panel.

Each certificate shows the logo of what it is: Gemini, Claude, OpenAI, Oracle,
Microsoft and so on, found from its name, then its issuer (_BRAND_ICONS). Many
certificates are hosted on badge platforms (Credly, credential.net, Oracle's
badge viewer), so the link's own site would show the platform's icon instead;
only a certificate from an unknown issuer falls back to its link's favicon.
Icons are fetched by the server and served same-origin, because the page's
CSP/COEP do not allow cross-origin images. Fetching is SSRF-safe: https only,
public IPs only, small image responses only, and results are cached.
"""

import ipaddress
import logging
import re
import socket
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlsplit

import psycopg
import requests
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
)
from pypdf import PdfReader

from app.guardrails import strip_invisible
from app.settings import Settings
from app.sql_guard import guarded_execute, maintenance_session
from app.ttl_cache import TTLCache

logger = logging.getLogger(__name__)

MAX_ICON_BYTES = 100_000
_ICON_CACHE: TTLCache[tuple[bytes, str]] = TTLCache(
    ttl_seconds=86_400, max_entries=48
)

_ISSUERS: tuple[tuple[str, str, str], ...] = (
    # (keyword regex, issuer, issuer URL used for the icon until the admin
    # edits it)
    (
        r"\b(microsoft|azure|az-\d{3})\b",
        "Microsoft",
        "https://learn.microsoft.com/credentials/",
    ),
    (r"\b(claude|anthropic)\b", "Anthropic", "https://www.anthropic.com/"),
    (r"\bopenai\b", "OpenAI", "https://openai.com/"),
    (
        r"\b(gemini|google cloud|partner specialist)\b",
        "Google Cloud",
        "https://cloud.google.com/",
    ),
    (r"\bgoogle\b", "Google", "https://www.google.com/"),
    (r"\b(oracle|oci)\b", "Oracle", "https://www.oracle.com/"),
    (r"\bdatabricks\b", "Databricks", "https://www.databricks.com/"),
    (
        r"\b(aws|amazon)\b",
        "Amazon Web Services",
        "https://aws.amazon.com/certification/",
    ),
    (r"\bnvidia\b", "NVIDIA", "https://www.nvidia.com/"),
    (r"\bspringer\b", "Springer", "https://link.springer.com/"),
    (r"\bieee\b", "IEEE", "https://ieeexplore.ieee.org/"),
    (
        r"\b(coursera|deeplearning\.ai)\b",
        "Coursera",
        "https://www.coursera.org/",
    ),
)
# (keyword regex, the site whose logo the certificate shows), tried on the
# certificate's name first ("Gemini" wins over the issuer "Google Cloud"), then
# on its issuer. Most specific first.
_BRAND_ICONS: tuple[tuple[str, str], ...] = (
    (r"\bgemini\b", "gemini.google.com"),
    (r"\bclaude\b", "claude.ai"),
    (r"\b(openai|chatgpt)\b", "openai.com"),
    (r"\b(oracle|oci)\b", "www.oracle.com"),
    (r"\b(microsoft|azure|az-\d{3})\b", "www.microsoft.com"),
    (r"\bdatabricks\b", "www.databricks.com"),
    (r"\b(aws|amazon)\b", "aws.amazon.com"),
    (r"\bnvidia\b", "www.nvidia.com"),
    (r"\banthropic\b", "www.anthropic.com"),
    (r"\bspringer\b", "link.springer.com"),
    (r"\bieee\b", "ieeexplore.ieee.org"),
    (r"\b(coursera|deeplearning\.ai)\b", "www.coursera.org"),
    (r"\bgoogle\b", "www.google.com"),
)
_SECTION_START = re.compile(
    r"(?im)^\s*(publications\s*&\s*)?certifications?\b.*$"
)
_SECTION_END = re.compile(r"(?m)^\s*[A-Z][A-Z &/]{3,}\s*$")
_BULLET = re.compile(r"^\s*[\u2022\u25cf\u25aa\u2023\u2043\-\*\ufffd]\s*")
_DASHES = re.compile(r"\s*[\ufffd\u2013\u2014]\s*")


class CertificateIn(BaseModel):
    """A certificate ready to publish (admin-entered or admin-approved)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=200)
    issuer: str = Field(min_length=1, max_length=100)
    url: str = Field(max_length=500, pattern=r"^https://[^\s/$.?#][^\s]*$")
    kind: Literal["certification", "publication"] = "certification"

    @field_validator("name", "issuer")
    @classmethod
    def clean(cls, value: str) -> str:
        return strip_invisible(value).strip()


class ExtractedCertificate(BaseModel):
    """Pydantic v2 model for a certificate found in the resume PDF.

    Extraction output is never published directly: it is stored as *pending*
    and an admin reviews, edits, and approves it.
    """

    model_config = ConfigDict(str_strip_whitespace=True, frozen=True)

    name: str = Field(min_length=4, max_length=200)
    issuer: str | None = Field(default=None, max_length=100)
    url: str | None = Field(default=None, pattern=r"^https://\S+$")
    kind: Literal["certification", "publication"] = "certification"
    source_page: int = Field(ge=1)
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("name")
    @classmethod
    def normalise_name(cls, value: str) -> str:
        value = _DASHES.sub(" - ", strip_invisible(value))
        return re.sub(r"\s+", " ", value).strip(" -")


class Certificate(CertificateIn):
    id: int
    status: Literal["pending", "approved", "rejected"] = "approved"


def _infer_issuer(name: str) -> tuple[str | None, str | None]:
    for pattern, issuer, url in _ISSUERS:
        if re.search(pattern, name, re.IGNORECASE):
            return issuer, url
    return None, None


def _section_text(text: str) -> str | None:
    """The CERTIFICATIONS section of a page's text, or None if absent."""
    start = _SECTION_START.search(text)
    if not start:
        return None
    body = text[start.end() :]
    end = _SECTION_END.search(body)
    return body[: end.start()] if end else body


def _section_items(body: str) -> list[str]:
    """One entry per bullet; wrapped continuation lines are joined on."""
    items: list[str] = []
    for line in body.splitlines():
        if not line.strip() or line.strip().isdigit():
            continue
        if _BULLET.match(line) or not items:
            items.append(_BULLET.sub("", line))
        else:
            items[-1] += " " + line.strip()  # wrapped continuation line
    return items


def _extracted(raw: str, page_number: int) -> ExtractedCertificate | None:
    """A validated certificate from one entry, or None if it is not one."""
    issuer, url = _infer_issuer(raw)
    publication = re.search(r"(?i)publication|journal|conference", raw)
    try:
        return ExtractedCertificate(
            name=raw,
            issuer=issuer,
            url=url,
            kind="publication" if publication else "certification",
            source_page=page_number,
            confidence=0.9 if issuer else 0.5,
        )
    except ValidationError:
        return None


def extract_certificates(pdf_path: Path) -> list[ExtractedCertificate]:
    """Parse the CERTIFICATIONS section of the resume into validated models."""
    found: list[ExtractedCertificate] = []
    seen: set[str] = set()
    reader = PdfReader(str(pdf_path))
    for page_number, page in enumerate(reader.pages, start=1):
        body = _section_text(page.extract_text() or "")
        if body is None:
            continue
        for raw in _section_items(body):
            item = _extracted(raw, page_number)
            if item is not None and item.name.casefold() not in seen:
                seen.add(item.name.casefold())
                found.append(item)
    return found


def ensure_certificates_table(database_url: str) -> None:
    with maintenance_session(), psycopg.connect(database_url) as connection:
        guarded_execute(
            connection,
            """
            CREATE TABLE IF NOT EXISTS certificates (
                id BIGSERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                issuer TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL DEFAULT 'certification',
                status TEXT NOT NULL DEFAULT 'pending',
                source TEXT NOT NULL DEFAULT 'admin',
                confidence REAL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """,
        )


def store_extracted_certificates(
    settings: Settings, items: list[ExtractedCertificate]
) -> int:
    """Insert newly extracted certificates as *pending*; skip names already
    known.
    """
    added = 0
    with psycopg.connect(settings.database_url) as connection:
        existing = {
            str(row[0]).casefold()
            for row in guarded_execute(
                connection, "SELECT name FROM certificates"
            ).fetchall()
        }
        for order, item in enumerate(items):
            if item.name.casefold() in existing:
                continue
            guarded_execute(
                connection,
                """
                INSERT INTO certificates
                    (name, issuer, url, kind, status, source, confidence,
                    sort_order)
                VALUES (%s, %s, %s, %s, 'pending', 'pdf_extraction', %s, %s)
                """,
                (
                    item.name,
                    item.issuer or "",
                    item.url or "",
                    item.kind,
                    item.confidence,
                    order,
                ),
            )
            added += 1
    return added


def sync_extracted_certificates(settings: Settings) -> int:
    # The PDF isn't in the image (it comes from object storage at startup); if
    # storage was unreachable there is nothing to extract yet. Skip quietly
    # instead of failing the rest of the startup maintenance.
    if not settings.resume_pdf_path.is_file():
        logger.warning("Resume PDF missing; skipping certificate extraction.")
        return 0
    return store_extracted_certificates(
        settings, extract_certificates(settings.resume_pdf_path)
    )


def list_certificates(
    settings: Settings, status: str | None = "approved"
) -> list[Certificate]:
    query = "SELECT id, name, issuer, url, kind, status FROM certificates"
    params: tuple[str, ...] | None = None
    if status:
        query += " WHERE status = %s"
        params = (status,)
    query += " ORDER BY sort_order, id"
    with psycopg.connect(settings.database_url) as connection:
        rows = guarded_execute(connection, query, params).fetchall()
    return [
        Certificate.model_construct(
            id=row[0],
            name=row[1],
            issuer=row[2],
            url=row[3],
            kind=row[4],
            status=row[5],
        )
        for row in rows
    ]


def add_certificate(settings: Settings, certificate: CertificateIn) -> int:
    """Admin-entered certificates are approved immediately."""
    with psycopg.connect(settings.database_url) as connection:
        row = guarded_execute(
            connection,
            """
            INSERT INTO certificates (name, issuer, url, kind, status,
            source, sort_order)
            VALUES (%s, %s, %s, %s, 'approved', 'admin',
                    (SELECT coalesce(max(sort_order), 0) + 1 FROM
                    certificates))
            RETURNING id
            """,
            (
                certificate.name,
                certificate.issuer,
                certificate.url,
                certificate.kind,
            ),
        ).fetchone()
    return int(row[0])


def approve_certificate(
    settings: Settings, certificate_id: int, reviewed: CertificateIn
) -> None:
    with psycopg.connect(settings.database_url) as connection:
        guarded_execute(
            connection,
            """
            UPDATE certificates
            SET name = %s, issuer = %s, url = %s, kind = %s, status =
            'approved'
            WHERE id = %s
            """,
            (
                reviewed.name,
                reviewed.issuer,
                reviewed.url,
                reviewed.kind,
                certificate_id,
            ),
        )


def reject_certificate(settings: Settings, certificate_id: int) -> None:
    """Hide a certificate. The row is kept as 'rejected' so re-extraction skips
    it.
    """
    with psycopg.connect(settings.database_url) as connection:
        guarded_execute(
            connection,
            "UPDATE certificates SET status = 'rejected' WHERE id = %s",
            (certificate_id,),
        )


def get_certificate_icon_source(
    settings: Settings, certificate_id: int
) -> tuple[str, str, str] | None:
    """(url, name, issuer) of an approved certificate, for its icon."""
    with psycopg.connect(settings.database_url) as connection:
        row = guarded_execute(
            connection,
            "SELECT url, name, issuer FROM certificates WHERE id = %s AND "
            "status = 'approved'",
            (certificate_id,),
        ).fetchone()
    return (
        (str(row[0] or ""), str(row[1] or ""), str(row[2] or ""))
        if row
        else None
    )


def get_certificate_url(settings: Settings, certificate_id: int) -> str | None:
    with psycopg.connect(settings.database_url) as connection:
        row = guarded_execute(
            connection,
            "SELECT url FROM certificates WHERE id = %s AND status = "
            "'approved'",
            (certificate_id,),
        ).fetchone()
    return str(row[0]) if row and row[0] else None


# --- icons
# ---------------------------------------------------------------------


def _is_public_host(host: str) -> bool:
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, 443)}
    except (socket.gaierror, UnicodeError):
        return False
    return bool(addresses) and all(
        ipaddress.ip_address(a).is_global for a in addresses
    )


def _safe_get(url: str) -> requests.Response | None:
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or not _is_public_host(parts.hostname)
    ):
        return None
    try:
        response = requests.get(
            url,
            timeout=5,
            allow_redirects=False,
            stream=True,
            headers={"User-Agent": "resume-portfolio-icon-fetcher/1.0"},
        )
    except requests.RequestException:
        return None
    return response


def _fetch_image(url: str, redirects: int = 3) -> tuple[bytes, str] | None:
    for _ in range(redirects + 1):
        response = _safe_get(url)
        if response is None:
            return None
        if response.is_redirect and response.headers.get("location"):
            url = urljoin(url, response.headers["location"])
            continue
        content_type = (
            response.headers.get("content-type", "").split(";")[0].strip()
        )
        if response.status_code != 200 or not content_type.startswith(
            "image/"
        ):
            return None
        if content_type == "image/svg+xml":
            return None  # SVG can carry script; only raster icons are proxied
        body = response.raw.read(MAX_ICON_BYTES + 1, decode_content=True)
        if not body or len(body) > MAX_ICON_BYTES:
            return None
        return body, content_type
    return None


def _letter_icon(label: str) -> tuple[bytes, str]:
    letter = (label.strip()[:1] or "?").upper()
    if not letter.isalnum():
        letter = "?"
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect "
        "width='32' height='32' rx='6' fill='#2a3832'/><text x='16' y='21' "
        "font-family='sans-serif' font-size='16' font-weight='700' "
        f"text-anchor='middle' fill='#acbc82'>{letter}</text></svg>"
    )
    return svg.encode(), "image/svg+xml"


def brand_icon_host(name: str, issuer: str = "") -> str | None:
    """The site whose logo this certificate shows, from its name, then its
    issuer.
    """
    for text in (name, issuer):
        for pattern, host in _BRAND_ICONS:
            if re.search(pattern, text, re.IGNORECASE):
                return host
    return None


def fetch_icon(
    url: str, label: str, brand_host: str | None = None
) -> tuple[bytes, str]:
    """Return (bytes, content type) for the brand's logo (``brand_host``) or
    else the link's favicon, or a letter badge."""
    host = brand_host or urlsplit(url).hostname or ""
    cached = _ICON_CACHE.get(host)
    if cached is not None:
        return cached
    icon = None
    if host:
        favicon = f"https://{host}/favicon.ico"
        sharp = f"https://www.google.com/s2/favicons?domain={host}&sz=64"
        # Brand logos: Google's 64 px icon first (sharper than most
        # favicon.ico).
        for source in (sharp, favicon) if brand_host else (favicon, sharp):
            icon = _fetch_image(source)
            if icon is not None:
                break
    result = icon or _letter_icon(label)
    _ICON_CACHE.set(host, result)
    return result
