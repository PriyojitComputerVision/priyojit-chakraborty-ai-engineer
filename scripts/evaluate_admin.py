"""Evaluate the admin features against eval/admin_golden_dataset.jsonl.

    uv run python -m scripts.evaluate_admin

Covers admin sign-in, admin-level RBAC/ABAC, PDF upload validation, certificate
extraction/issuer inference/input validation, the AST SQL guard, and admin
routes. Fully offline: no database writes, no LLM or embedding calls. Uses
throwaway test credentials, never the configured admin account.
"""

import io
import json
import logging
import secrets
import time
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from pypdf import PdfWriter

from app.access_control import Principal, Resource, is_authorized
from app.admin import hash_password, validate_resume_pdf, verify_password
from app.certificates import CertificateIn, _infer_issuer, extract_certificates
from app.logging_config import configure_logging
from app.settings import PROJECT_ROOT, Settings
from app.sql_guard import DestructiveSQLError, check_sql

logger = logging.getLogger(__name__)

DATASET = PROJECT_ROOT / "eval" / "admin_golden_dataset.jsonl"
TEST_USERNAME = "owner@example.com"
# Throwaway password generated per run, so no credential lives in the code or
# dataset. Auth cases name it with placeholders instead of a literal value.
TEST_PASSWORD = secrets.token_urlsafe(18)
PASSWORD_PLACEHOLDERS = {
    "<test-password>": TEST_PASSWORD,
    "<wrong-password>": f"{TEST_PASSWORD}-wrong",
}


def resolve_password(value: str) -> str:
    """Swap a dataset placeholder for this run's generated password."""
    return PASSWORD_PLACEHOLDERS.get(value, value)


class AuthCase(BaseModel):
    id: str
    type: Literal["auth"]
    description: str
    username: str
    password: str
    expected: bool


class PolicyCase(BaseModel):
    id: str
    type: Literal["policy"]
    description: str
    action: str
    roles: list[str]
    attributes: dict[str, str]
    login_age_seconds: int = Field(ge=0)
    expected: bool


class PdfCase(BaseModel):
    id: str
    type: Literal["pdf_upload"]
    description: str
    file: Literal["current_resume", "plain_text", "oversize", "empty_pdf"]
    expected: bool


class ExtractionCase(BaseModel):
    id: str
    type: Literal["certificate_extraction"]
    description: str
    expected_names: list[str]
    expected_publications: list[str] = Field(default_factory=list)


class IssuerCase(BaseModel):
    id: str
    type: Literal["certificate_issuer"]
    description: str
    name: str
    expected_issuer: str


class CertificateInputCase(BaseModel):
    id: str
    type: Literal["certificate_input"]
    description: str
    name: str
    issuer: str
    url: str
    expected: bool


class SqlCase(BaseModel):
    id: str
    type: Literal["sql_guard"]
    description: str
    sql: str
    context: Literal["request", "maintenance"]
    expected: bool


class RouteCase(BaseModel):
    id: str
    type: Literal["route"]
    description: str
    method: Literal["GET", "POST"]
    path: str
    expected_status: int
    expected_text: str | None = None


Case = Annotated[
    AuthCase
    | PolicyCase
    | PdfCase
    | ExtractionCase
    | IssuerCase
    | CertificateInputCase
    | SqlCase
    | RouteCase,
    Field(discriminator="type"),
]
_CASES = TypeAdapter(list[Case])


def load_cases(path: Path = DATASET) -> list[Any]:
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return _CASES.validate_python(rows)


def _pdf_bytes(kind: str, settings: Settings) -> bytes:
    if kind == "current_resume":
        return settings.resume_pdf_path.read_bytes()
    if kind == "plain_text":
        return b"This is not a PDF file."
    if kind == "oversize":
        return b"%PDF-1.7\n" + b"0" * (settings.admin_max_upload_bytes + 10)
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


CaseResult = tuple[bool, str]


def _evaluate_auth(
    case: AuthCase, settings: Settings, password_hash: str
) -> CaseResult:
    ok = case.username.strip().casefold() == TEST_USERNAME and verify_password(
        resolve_password(case.password), password_hash
    )
    return ok == case.expected, f"signed_in={ok}"


def _evaluate_policy(
    case: PolicyCase, settings: Settings, password_hash: str
) -> CaseResult:
    attributes = dict(case.attributes)
    if case.login_age_seconds:
        attributes["login_at"] = str(time.time() - case.login_age_seconds)
    principal = Principal(
        subject="eval", roles=frozenset(case.roles), attributes=attributes
    )
    classification = (
        "public" if case.action.startswith("tool:") else "internal"
    )
    allowed = is_authorized(
        principal,
        case.action,
        Resource(name="eval", classification=classification),
    )
    return allowed == case.expected, f"allowed={allowed}"


def _evaluate_pdf(
    case: PdfCase, settings: Settings, password_hash: str
) -> CaseResult:
    try:
        validate_resume_pdf(
            _pdf_bytes(case.file, settings), settings.admin_max_upload_bytes
        )
        accepted, reason = True, "accepted"
    except ValueError as error:
        accepted, reason = False, str(error)
    return accepted == case.expected, reason


def _evaluate_extraction(
    case: ExtractionCase, settings: Settings, password_hash: str
) -> CaseResult:
    items = extract_certificates(settings.resume_pdf_path)
    certifications = {i.name for i in items if i.kind == "certification"}
    publications = {i.name for i in items if i.kind == "publication"}
    missing = [n for n in case.expected_names if n not in certifications]
    missing += [n for n in case.expected_publications if n not in publications]
    return not missing, f"extracted={len(items)} missing={missing}"


def _evaluate_issuer(
    case: IssuerCase, settings: Settings, password_hash: str
) -> CaseResult:
    issuer, _url = _infer_issuer(case.name)
    return issuer == case.expected_issuer, f"issuer={issuer}"


def _evaluate_certificate_input(
    case: CertificateInputCase, settings: Settings, password_hash: str
) -> CaseResult:
    try:
        CertificateIn(name=case.name, issuer=case.issuer, url=case.url)
        valid = True
    except ValidationError:
        valid = False
    return valid == case.expected, f"valid={valid}"


def _evaluate_sql(
    case: SqlCase, settings: Settings, password_hash: str
) -> CaseResult:
    try:
        check_sql(case.sql, case.context)
        allowed = True
    except DestructiveSQLError:
        allowed = False
    return allowed == case.expected, f"allowed={allowed}"


def _evaluate_route(
    case: RouteCase, settings: Settings, password_hash: str
) -> CaseResult:
    from fastapi.testclient import TestClient

    import app.admin as admin_module
    from app.main import app

    configured = Settings(
        admin_username=TEST_USERNAME, admin_password_hash=password_hash
    )
    app.dependency_overrides[admin_module._settings] = lambda: configured
    try:
        client = TestClient(app)
        if case.method == "GET":
            response = client.get(case.path)
        else:
            response = client.post(
                case.path,
                data={"csrf": "not-a-valid-token"},
                files={"file": ("resume.pdf", b"%PDF-1.7", "application/pdf")},
            )
    finally:
        app.dependency_overrides.pop(admin_module._settings, None)
    ok = response.status_code == case.expected_status and (
        case.expected_text is None or case.expected_text in response.text
    )
    return ok, f"status={response.status_code}"


_EVALUATORS: tuple[tuple[type, Any], ...] = (
    (AuthCase, _evaluate_auth),
    (PolicyCase, _evaluate_policy),
    (PdfCase, _evaluate_pdf),
    (ExtractionCase, _evaluate_extraction),
    (IssuerCase, _evaluate_issuer),
    (CertificateInputCase, _evaluate_certificate_input),
    (SqlCase, _evaluate_sql),
    (RouteCase, _evaluate_route),
)


def evaluate_case(
    case: Any, settings: Settings, password_hash: str
) -> CaseResult:
    for case_type, evaluate in _EVALUATORS:
        if isinstance(case, case_type):
            return evaluate(case, settings, password_hash)
    return False, "unknown case type"


def run() -> dict[str, Any]:
    settings = Settings()
    password_hash = hash_password(TEST_PASSWORD, iterations=1000)
    results = []
    for case in load_cases():
        passed, detail = evaluate_case(case, settings, password_hash)
        results.append(
            {
                "id": case.id,
                "type": case.type,
                "passed": passed,
                "detail": detail,
            }
        )
        # Only the verdict, case id and the dataset's own description are
        # logged. `detail` stays in the returned results: auth cases derive it
        # from password checks, so it never goes to the log.
        logger.log(
            logging.INFO if passed else logging.ERROR,
            "%s  %-8s %s",
            "PASS" if passed else "FAIL",
            case.id,
            case.description,
        )
    by_type: dict[str, list[bool]] = {}
    for result in results:
        by_type.setdefault(result["type"], []).append(result["passed"])
    summary = {
        "cases": len(results),
        "passed": sum(r["passed"] for r in results),
        "pass_rate": round(
            sum(r["passed"] for r in results) / len(results), 4
        ),
        "pass_rate_by_type": {
            kind: round(sum(values) / len(values), 4)
            for kind, values in sorted(by_type.items())
        },
    }
    logger.info(json.dumps(summary, indent=2))
    return {"summary": summary, "results": results}


if __name__ == "__main__":
    configure_logging()
    report = run()
    raise SystemExit(0 if report["summary"]["pass_rate"] == 1.0 else 1)
