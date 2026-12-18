"""Admin resume upload: MIME check, storage must succeed, rollback covers
storage.

Object storage is where the resume lives (the PDF isn't in git or the image),
so an upload only counts once storage has it, and a failed re-index puts the
previous PDF back on disk and in storage.
"""

from pathlib import Path

import pytest

import app.admin as admin_module
import app.index_sync as index_sync_module
from app.admin import ResumeUploadError, check_upload_type, start_resume_update
from app.settings import Settings

OLD = b"%PDF-old resume"
NEW = b"%PDF-new resume"


@pytest.mark.parametrize(
    ("content_type", "filename"),
    [
        ("application/pdf", "resume.pdf"),
        ("application/pdf; charset=binary", "Resume.PDF"),
        ("application/x-pdf", "cv.pdf"),
    ],
)
def test_pdf_uploads_pass_the_type_check(
    content_type: str, filename: str
) -> None:
    check_upload_type(content_type, filename)


@pytest.mark.parametrize(
    ("content_type", "filename"),
    [
        ("text/html", "resume.pdf"),  # declared type isn't a PDF
        ("image/png", "resume.pdf"),
        ("application/octet-stream", "resume.pdf"),
        ("application/pdf", "resume.exe"),  # name isn't .pdf
        ("application/pdf", "resume.pdf.html"),
        (None, "resume.pdf"),
        ("application/pdf", None),
    ],
)
def test_non_pdf_uploads_are_rejected(
    content_type: str | None, filename: str | None
) -> None:
    with pytest.raises(ResumeUploadError) as error:
        check_upload_type(content_type, filename)
    assert error.value.code == "wrong_type"


@pytest.fixture
def stored_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(OLD)
    admin_module.UPDATE_STATE.in_progress = False
    admin_module.UPDATE_STATE.error = None
    return Settings(
        resume_pdf_path=pdf, s3_bucket="resume", resume_pdf_delivery="auto"
    )


def test_upload_is_refused_when_storage_cannot_be_updated(
    stored_resume: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def storage_down(_settings: Settings) -> str:
        raise OSError("storage unreachable")

    started: list[object] = []
    monkeypatch.setattr(admin_module, "upload_resume_pdf", storage_down)
    monkeypatch.setattr(
        admin_module.threading,
        "Thread",
        lambda **kwargs: started.append(kwargs),
    )

    with pytest.raises(ResumeUploadError) as error:
        start_resume_update(stored_resume, NEW)

    assert error.value.code == "storage"
    assert (
        stored_resume.resume_pdf_path.read_bytes() == OLD
    )  # previous resume still live
    assert not stored_resume.resume_pdf_path.with_suffix(
        ".previous.pdf"
    ).exists()
    assert admin_module.UPDATE_STATE.in_progress is False
    assert not started  # no re-index of a resume that wasn't published


def test_upload_reaches_storage_before_reindexing(
    stored_resume: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    uploaded: list[bytes] = []
    started: list[dict] = []

    class FakeThread:
        def __init__(self, **kwargs: object) -> None:
            started.append(kwargs)

        def start(self) -> None:
            pass

    monkeypatch.setattr(
        admin_module,
        "upload_resume_pdf",
        lambda settings: (
            uploaded.append(settings.resume_pdf_path.read_bytes()) or "key"
        ),
    )
    monkeypatch.setattr(admin_module.threading, "Thread", FakeThread)

    start_resume_update(stored_resume, NEW)

    assert uploaded == [NEW]
    assert stored_resume.resume_pdf_path.read_bytes() == NEW
    assert len(started) == 1
    admin_module.UPDATE_STATE.in_progress = False


def test_local_delivery_does_not_need_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(OLD)
    settings = Settings(
        resume_pdf_path=pdf, s3_bucket="", resume_pdf_delivery="local"
    )

    class FakeThread:
        def __init__(self, **_kwargs: object) -> None: ...

        def start(self) -> None: ...

    monkeypatch.setattr(
        admin_module,
        "upload_resume_pdf",
        lambda _settings: pytest.fail("storage not used"),
    )
    monkeypatch.setattr(admin_module.threading, "Thread", FakeThread)
    admin_module.UPDATE_STATE.in_progress = False

    start_resume_update(settings, NEW)

    assert pdf.read_bytes() == NEW
    admin_module.UPDATE_STATE.in_progress = False


def test_failed_reindex_restores_the_previous_pdf_on_disk_and_in_storage(
    stored_resume: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup = stored_resume.resume_pdf_path.with_suffix(".previous.pdf")
    backup.write_bytes(OLD)
    stored_resume.resume_pdf_path.write_bytes(NEW)
    uploaded: list[bytes] = []

    def reindex_fails(_settings: Settings, force: bool = False) -> str:
        raise RuntimeError("embedding service down")

    monkeypatch.setattr(
        index_sync_module, "ensure_index_current", reindex_fails
    )
    monkeypatch.setattr(
        admin_module,
        "upload_resume_pdf",
        lambda settings: (
            uploaded.append(settings.resume_pdf_path.read_bytes()) or "key"
        ),
    )
    admin_module.UPDATE_STATE.in_progress = True

    admin_module._run_resume_update(stored_resume, backup)

    assert stored_resume.resume_pdf_path.read_bytes() == OLD
    assert uploaded == [OLD]  # storage gets the previous PDF back too
    assert (
        admin_module.UPDATE_STATE.error == admin_module.UPDATE_FAILED_MESSAGE
    )
    assert admin_module.UPDATE_STATE.in_progress is False
