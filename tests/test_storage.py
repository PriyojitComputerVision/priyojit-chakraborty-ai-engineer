import hashlib
from pathlib import Path
from typing import Any

import pytest

from app import storage
from app.settings import Settings


class FakeS3:
    def __init__(self) -> None:
        self.upload_args: tuple[Any, ...] | None = None
        self.download_args: tuple[Any, ...] | None = None

    def upload_file(self, *args: Any, **kwargs: Any) -> None:
        self.upload_args = (*args, kwargs)

    def generate_presigned_url(self, *args: Any, **kwargs: Any) -> str:
        self.download_args = (*args, kwargs)
        return "https://example.test/signed"


def test_ingestion_uploads_pdf_privately_to_configured_s3_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-test")
    s3 = FakeS3()
    monkeypatch.setattr(storage.boto3, "client", lambda *_args, **_kwargs: s3)

    key = storage.upload_resume_pdf(
        Settings(
            resume_pdf_path=pdf,
            s3_bucket="resume-bucket",
            s3_object_key="resumes/candidate.pdf",
        )
    )

    assert key == "resumes/candidate.pdf"
    assert s3.upload_args is not None
    assert s3.upload_args[1:3] == ("resume-bucket", "resumes/candidate.pdf")
    assert s3.upload_args[3]["ExtraArgs"] == {
        "ContentType": "application/pdf",
        "ServerSideEncryption": "AES256",
        "Metadata": {"sha256": hashlib.sha256(b"%PDF-test").hexdigest()},
    }


def test_download_url_is_short_lived_and_object_specific(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s3 = FakeS3()
    monkeypatch.setattr(storage.boto3, "client", lambda *_args, **_kwargs: s3)

    url = storage.create_resume_download_url(
        Settings(
            s3_bucket="resume-bucket", s3_object_key="resumes/candidate.pdf"
        )
    )

    assert url == "https://example.test/signed"
    assert s3.download_args is not None
    params = s3.download_args[1]["Params"]
    assert params["Bucket"] == "resume-bucket"
    assert params["Key"] == "resumes/candidate.pdf"
    assert s3.download_args[1]["ExpiresIn"] == 300


def test_s3_client_uses_the_configured_bucket_region(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    s3 = FakeS3()

    def fake_client(service: str, **kwargs: Any) -> FakeS3:
        captured["service"] = service
        captured.update(kwargs)
        return s3

    monkeypatch.setattr(storage.boto3, "client", fake_client)
    storage.create_resume_download_url(
        Settings(
            s3_bucket="resume-bucket",
            s3_region="us-east-1",
            s3_endpoint_url="",
            aws_access_key_id="",
            aws_secret_access_key="",
        )
    )

    config = captured.pop("config")
    assert captured == {"service": "s3", "region_name": "us-east-1"}
    assert config.signature_version == "s3v4"
    assert config.s3 == {"addressing_style": "virtual"}


def test_s3_compatible_endpoint_uses_path_style(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Neon storage / MinIO / R2: custom endpoint, SigV4, path-style URLs."""
    captured: dict[str, Any] = {}

    def fake_client(service: str, **kwargs: Any) -> FakeS3:
        captured.update(kwargs)
        return FakeS3()

    monkeypatch.setattr(storage.boto3, "client", fake_client)
    storage.create_resume_download_url(
        Settings(
            s3_bucket="resume",
            s3_region="us-east-2",
            s3_endpoint_url="https://storage.example.test",
            aws_access_key_id="key",
            aws_secret_access_key="secret",
        )
    )
    assert captured["endpoint_url"] == "https://storage.example.test"
    assert captured["config"].signature_version == "s3v4"
    assert captured["config"].s3 == {"addressing_style": "path"}


def test_citation_url_displays_the_pdf_inline_on_a_valid_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s3 = FakeS3()
    monkeypatch.setattr(storage.boto3, "client", lambda *_args, **_kwargs: s3)

    url = storage.create_resume_page_url(Settings(s3_bucket="resume"), page=1)

    assert url == "https://example.test/signed"
    assert s3.download_args is not None
    assert s3.download_args[1]["Params"][
        "ResponseContentDisposition"
    ].startswith("inline;")


def test_citation_page_is_validated_against_the_stored_pdf() -> None:
    with pytest.raises(ValueError):
        storage.create_resume_page_url(Settings(s3_bucket="resume"), page=99)


def test_s3_operations_fail_explicitly_when_bucket_is_missing() -> None:
    with pytest.raises(storage.S3ConfigurationError):
        storage.create_resume_download_url(Settings(s3_bucket=""))


def test_s3_health_check_reports_rejected_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from botocore.exceptions import ClientError

    class RejectingS3(FakeS3):
        def head_object(self, **_kwargs: Any) -> None:
            raise ClientError(
                {"Error": {"Code": "InvalidAccessKeyId"}}, "HeadObject"
            )

    monkeypatch.setattr(
        storage.boto3, "client", lambda *_a, **_k: RejectingS3()
    )
    storage.reset_s3_health_cache()
    settings = Settings(s3_bucket="resume", resume_pdf_delivery="auto")

    healthy, reason = storage.check_s3_object(settings)

    assert not healthy
    assert "InvalidAccessKeyId" in reason
    assert storage.s3_delivery_available(settings) is False
    storage.reset_s3_health_cache()


def test_delivery_mode_overrides_the_health_check() -> None:
    assert (
        storage.s3_delivery_available(Settings(resume_pdf_delivery="local"))
        is False
    )
    assert (
        storage.s3_delivery_available(
            Settings(s3_bucket="x", resume_pdf_delivery="s3")
        )
        is True
    )


class _RestoreS3:
    def __init__(self, body: bytes, sha: str | None, modified: float) -> None:
        from datetime import UTC, datetime

        self.body = body
        self.head = {
            "Metadata": {"sha256": sha} if sha else {},
            "LastModified": datetime.fromtimestamp(modified, UTC),
        }
        self.downloads = 0

    def head_object(self, **_: Any) -> dict[str, Any]:
        return self.head

    def download_file(self, _bucket: str, _key: str, target: str) -> None:
        self.downloads += 1
        Path(target).write_bytes(self.body)


def _restore_settings(path: Path) -> Settings:
    return Settings(
        s3_bucket="resume", resume_pdf_path=path, resume_pdf_delivery="auto"
    )


def test_restore_downloads_a_newer_admin_upload(monkeypatch, tmp_path) -> None:
    import hashlib
    import os

    local = tmp_path / "resume.pdf"
    local.write_bytes(b"%PDF-old")
    os.utime(local, (1_000, 1_000))
    new = b"%PDF-new resume"
    fake = _RestoreS3(new, hashlib.sha256(new).hexdigest(), modified=2_000)
    monkeypatch.setattr(storage, "_client", lambda settings: fake)
    assert (
        storage.restore_resume_from_storage(_restore_settings(local)) is True
    )
    assert local.read_bytes() == new


def test_restore_keeps_a_newer_git_deployed_pdf(monkeypatch, tmp_path) -> None:
    import os

    local = tmp_path / "resume.pdf"
    local.write_bytes(b"%PDF-from-git")
    os.utime(local, (5_000, 5_000))
    fake = _RestoreS3(b"%PDF-older-upload", "different", modified=2_000)
    monkeypatch.setattr(storage, "_client", lambda settings: fake)
    assert (
        storage.restore_resume_from_storage(_restore_settings(local)) is False
    )
    assert fake.downloads == 0


def test_restore_skips_identical_and_rejects_non_pdf(
    monkeypatch, tmp_path
) -> None:
    import hashlib
    import os

    local = tmp_path / "resume.pdf"
    local.write_bytes(b"%PDF-same")
    os.utime(local, (1_000, 1_000))
    same = _RestoreS3(
        b"%PDF-same", hashlib.sha256(b"%PDF-same").hexdigest(), 9_000
    )
    monkeypatch.setattr(storage, "_client", lambda settings: same)
    assert (
        storage.restore_resume_from_storage(_restore_settings(local)) is False
    )
    assert same.downloads == 0

    junk = _RestoreS3(b"<html>not a pdf</html>", "other", 9_000)
    monkeypatch.setattr(storage, "_client", lambda settings: junk)
    assert (
        storage.restore_resume_from_storage(_restore_settings(local)) is False
    )
    assert local.read_bytes() == b"%PDF-same"
