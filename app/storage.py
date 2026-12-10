import logging
import threading
import time
from functools import lru_cache
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pypdf import PdfReader

from app.settings import Settings

logger = logging.getLogger(__name__)

RESUME_DOWNLOAD_NAME = "Priyojit_Chakraborty_Resume.pdf"
_S3_HEALTH_TTL_SECONDS = 300.0
_s3_health_lock = threading.Lock()
_s3_health_cache: dict[tuple[str, str, str, str], tuple[float, bool]] = {}


class S3ConfigurationError(RuntimeError):
    pass


def _client(settings: Settings):
    if not settings.s3_bucket:
        raise S3ConfigurationError("Set S3_BUCKET to enable resume PDF storage.")
    has_access_key = bool(settings.aws_access_key_id)
    has_secret_key = bool(settings.aws_secret_access_key)
    if has_access_key != has_secret_key:
        raise S3ConfigurationError(
            "Set both AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, or configure an IAM role."
        )
    arguments = {
        "region_name": settings.s3_region,
        # SigV4 + regional virtual-hosted endpoint. The legacy global endpoint with
        # SigV2 signatures is rejected for newer regions and KMS-encrypted objects.
        "config": Config(
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
            retries={"max_attempts": 2, "mode": "standard"},
            connect_timeout=5,
            read_timeout=10,
        ),
    }
    if has_access_key and has_secret_key:
        arguments["aws_access_key_id"] = settings.aws_access_key_id
        arguments["aws_secret_access_key"] = settings.aws_secret_access_key
        if settings.aws_session_token:
            arguments["aws_session_token"] = settings.aws_session_token
    return boto3.client("s3", **arguments)


def upload_resume_pdf(settings: Settings) -> str:
    if not settings.resume_pdf_path.is_file():
        raise FileNotFoundError(f"Resume PDF was not found: {settings.resume_pdf_path}")
    client = _client(settings)
    client.upload_file(
        str(settings.resume_pdf_path),
        settings.s3_bucket,
        settings.s3_object_key,
        ExtraArgs={
            "ContentType": "application/pdf",
            "ServerSideEncryption": "AES256",
        },
    )
    return settings.s3_object_key


def check_s3_object(settings: Settings) -> tuple[bool, str]:
    """Verify credentials, bucket, region, and object with a real S3 request.

    Presigning is a purely local computation, so an invalid key, the wrong bucket
    region, or a missing object only surfaces when the browser follows the URL.
    """
    try:
        _client(settings).head_object(
            Bucket=settings.s3_bucket, Key=settings.s3_object_key
        )
    except S3ConfigurationError as error:
        return False, str(error)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "ClientError")
        region = error.response.get("ResponseMetadata", {}).get(
            "HTTPHeaders", {}
        ).get("x-amz-bucket-region")
        hint = f" (bucket region is {region})" if region else ""
        return False, f"S3 rejected HeadObject: {code}{hint}"
    except BotoCoreError as error:
        return False, f"S3 is unreachable: {type(error).__name__}"
    return True, "ok"


def s3_delivery_available(settings: Settings) -> bool:
    """Return whether presigned S3 URLs will work, honouring RESUME_PDF_DELIVERY."""
    if settings.resume_pdf_delivery == "local":
        return False
    if settings.resume_pdf_delivery == "s3":
        return True
    cache_key = (
        settings.s3_bucket,
        settings.s3_object_key,
        settings.s3_region,
        settings.aws_access_key_id,
    )
    now = time.monotonic()
    with _s3_health_lock:
        cached = _s3_health_cache.get(cache_key)
        if cached is not None and now - cached[0] < _S3_HEALTH_TTL_SECONDS:
            return cached[1]
    healthy, reason = check_s3_object(settings)
    if not healthy:
        logger.warning("Serving resume PDF from the app; %s", reason)
    with _s3_health_lock:
        _s3_health_cache[cache_key] = (now, healthy)
    return healthy


def reset_s3_health_cache() -> None:
    with _s3_health_lock:
        _s3_health_cache.clear()


@lru_cache(maxsize=4)
def _page_count(pdf_path: Path, modified_ns: int) -> int:
    return len(PdfReader(str(pdf_path)).pages)


def validate_resume_page(settings: Settings, page: int) -> None:
    if page < 1:
        raise ValueError("Resume page numbers start at 1.")
    pdf_path = settings.resume_pdf_path
    if not pdf_path.is_file():
        raise FileNotFoundError(f"Resume PDF was not found: {pdf_path}")
    if page > _page_count(pdf_path, pdf_path.stat().st_mtime_ns):
        raise ValueError("Requested resume page does not exist.")


def _presigned_get(settings: Settings, disposition: str) -> str:
    client = _client(settings)
    return client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": settings.s3_bucket,
            "Key": settings.s3_object_key,
            "ResponseContentDisposition": f'{disposition}; filename="{RESUME_DOWNLOAD_NAME}"',
            "ResponseContentType": "application/pdf",
        },
        ExpiresIn=settings.s3_presign_expiry_seconds,
    )


def create_resume_download_url(settings: Settings) -> str:
    return _presigned_get(settings, "attachment")


def create_resume_page_url(settings: Settings, page: int) -> str:
    validate_resume_page(settings, page)
    return _presigned_get(settings, "inline")
