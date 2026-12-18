import argparse
import hashlib
import logging
from collections.abc import Sequence
from pathlib import Path

from boto3.exceptions import S3UploadFailedError
from botocore.exceptions import BotoCoreError, ClientError
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from app.database import initialize_database, replace_resume_chunks
from app.embeddings import OpenRouterEmbeddings
from app.guardrails import sanitize_retrieved_text
from app.index_sync import CHUNK_OVERLAP, CHUNK_SIZE, CHUNKING
from app.logging_config import configure_logging
from app.settings import Settings
from app.sql_guard import maintenance_session
from app.storage import S3ConfigurationError, upload_resume_pdf
from app.usage import key_pool

logger = logging.getLogger(__name__)


def read_resume_chunks(
    pdf_path: Path,
) -> list[tuple[str, dict[str, int | str]]]:
    if not pdf_path.is_file():
        raise FileNotFoundError(f"Resume PDF was not found: {pdf_path}")

    reader = PdfReader(str(pdf_path))
    pdf_info = reader.metadata
    document_metadata = {
        "title": _metadata_text(
            getattr(pdf_info, "title", None), pdf_path.stem
        ),
        "author": _metadata_text(getattr(pdf_info, "author", None), "Unknown"),
        "subject": _metadata_text(
            getattr(pdf_info, "subject", None), "Resume"
        ),
        "creator": _metadata_text(
            getattr(pdf_info, "creator", None), "Unknown"
        ),
        "producer": _metadata_text(
            getattr(pdf_info, "producer", None), "Unknown"
        ),
        "source": pdf_path.name,
        "document_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
        "page_count": len(reader.pages),
        "chunking": CHUNKING,
    }
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        add_start_index=True,
    )
    chunks: list[tuple[str, dict[str, int | str]]] = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").replace("\ufffd", " ")
        for document in splitter.create_documents(
            [text],
            metadatas=[{**document_metadata, "page": page_number}],
        ):
            if document.page_content.strip():
                # Data-poisoning guardrail: instruction-like or hidden text in
                # the PDF is neutralised before it is embedded and indexed.
                content, findings = sanitize_retrieved_text(
                    document.page_content
                )
                metadata = dict(document.metadata)
                metadata["chunk_index"] = len(chunks)
                if findings:
                    logger.warning(
                        "Neutralised suspicious text in page %s chunk %s: %s",
                        page_number,
                        metadata["chunk_index"],
                        ", ".join(findings),
                    )
                    metadata["guardrail_findings"] = ",".join(findings)
                chunks.append((content, metadata))
    return chunks


def _metadata_text(value: object, fallback: str) -> str:
    if value is None:
        return fallback
    return str(value).strip()[:256] or fallback


def _upload_pdf_best_effort(settings: Settings) -> bool:
    """Upload to S3 without letting storage problems block indexing.

    The PDF is also served by the app when S3 is unavailable, so a bad AWS key
    or bucket must not leave the retrieval index empty (which makes every chat
    question look out of scope).
    """
    try:
        upload_resume_pdf(settings)
    except (
        S3ConfigurationError,
        S3UploadFailedError,
        BotoCoreError,
        ClientError,
    ) as error:
        logger.warning(
            "Skipping S3 upload; continuing with indexing: %s", error
        )
        return False
    return True


def ingest_resume(settings: Settings, upload: bool = True) -> int:
    chunks = read_resume_chunks(settings.resume_pdf_path)
    if not chunks:
        raise ValueError("The resume PDF contains no extractable text.")
    if upload:
        _upload_pdf_best_effort(settings)
    embeddings = OpenRouterEmbeddings(
        key_pool=key_pool(settings),
        model=settings.embedding_model,
        site_url=settings.public_base_url,
        site_name="Priyojit Chakraborty Resume",
        dimension=settings.embedding_dimension,
        max_retries=settings.embedding_max_retries,
    )
    embedded_chunks: list[tuple[str, dict[str, int | str], list[float]]] = []
    batch_size = 8
    for start in range(0, len(chunks), batch_size):
        batch: Sequence[tuple[str, dict[str, int | str]]] = chunks[
            start : start + batch_size
        ]
        vectors = embeddings.embed_documents([content for content, _ in batch])
        embedded_chunks.extend(
            (content, metadata, vector)
            for (content, metadata), vector in zip(batch, vectors, strict=True)
        )

    # Schema changes and TRUNCATE pass the AST SQL guard only inside an
    # explicit maintenance session; request handlers never open one.
    with maintenance_session():
        initialize_database(
            settings.database_url, settings.embedding_dimension
        )
        return replace_resume_chunks(settings, embedded_chunks)


def main() -> None:
    parser = argparse.ArgumentParser(description="Index the resume PDF.")
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Do not upload the PDF to S3.",
    )
    arguments = parser.parse_args()
    configure_logging()
    count = ingest_resume(Settings(), upload=not arguments.skip_upload)
    logger.info(f"Indexed {count} resume chunks.")


if __name__ == "__main__":
    main()
