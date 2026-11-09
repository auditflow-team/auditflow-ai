"""PDF -> document_pages only. No PageStore reader, schema change, chunks or embeddings.

Run from backend/: python -m scripts.ingest_document_pages --help
The caller must explicitly select the URL environment variable and expected database.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys
import uuid

import pymupdf
from sqlalchemy import Engine, create_engine, text

AI_DIR = Path(__file__).resolve().parents[2] / "ai"
if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))

from pdf_parser import InMemoryPageStore, PdfPageService  # noqa: E402
from pdf_parser.extract import PARSER_VERSION, sha256_bytes  # noqa: E402
from pdf_parser.models import DocRef, DocRefLike, ParsedDocument  # noqa: E402


class IngestionError(ValueError):
    """Invalid input, stale document metadata or a different database than requested."""


@dataclass(frozen=True)
class IngestionResult:
    document_id: uuid.UUID
    sha256: str
    pages: int
    parser_version: str
    status: str  # written | unchanged


def checked_ref(ref: DocRefLike) -> DocRef:
    try:
        document_id = uuid.UUID(str(ref.document_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise IngestionError("document_id must be a UUID, not a doc_key") from exc
    if not isinstance(ref.version, str) or not ref.version.strip() or len(ref.version) > 32:
        raise IngestionError("version must be nonempty and fit VARCHAR(32)")
    if not isinstance(ref.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", ref.sha256):
        raise IngestionError("sha256 must be a lowercase SHA-256 hex digest")
    return DocRef(document_id, ref.version, ref.sha256)


def validate_pages(parsed: ParsedDocument, ref: DocRef, page_count: int) -> datetime:
    """Validate against the physical PDF page count, including trailing blank pages."""
    if checked_ref(parsed.document) != ref:
        raise IngestionError("Parsed document ID/version/SHA does not match the requested DocRef")
    if type(page_count) is not int or page_count < 1 or len(parsed.pages) != page_count:
        raise IngestionError("Parsed page count differs from the complete PDF")
    if [p.page for p in parsed.pages] != list(range(1, page_count + 1)) or any(
        type(p.page) is not int for p in parsed.pages
    ):
        raise IngestionError("Pages must be consecutive 1..N with no missing or duplicate pages")
    if parsed.parser_version != PARSER_VERSION or not 1 <= len(parsed.parser_version) <= 32:
        raise IngestionError("parser_version must match this parser and fit VARCHAR(32)")
    for page in parsed.pages:
        if checked_ref(page.document) != ref or page.parser_version != parsed.parser_version:
            raise IngestionError("Mixed page DocRefs or parser versions")
        if not isinstance(page.text, str):
            raise IngestionError("Page text must be a string (blank pages use an empty string)")
    try:
        parsed_at = datetime.fromisoformat(parsed.parsed_at)
        if parsed_at.utcoffset() is None:
            raise ValueError("missing timezone")
    except (ValueError, TypeError) as exc:
        raise IngestionError("parsed_at must be an ISO timestamp with timezone") from exc
    return parsed_at


def _check_database(conn, expected_database: str) -> None:
    if not expected_database or conn.dialect.name != "postgresql":
        raise IngestionError("An explicit PostgreSQL database name is required")
    if conn.execute(text("SELECT current_database()")).scalar_one() != expected_database:
        raise IngestionError("Connected database differs from the explicitly selected database")


def _source(conn, ref: DocRef, *, lock: bool = False) -> dict:
    row = conn.execute(text(
        "SELECT * FROM public.documents WHERE id=:id"
        + (" FOR UPDATE" if lock else "")
    ), {"id": ref.document_id}).mappings().first()
    if row is None or (row["id"], row["version"], row["sha256"]) != (
        ref.document_id, ref.version, ref.sha256
    ):
        raise IngestionError("documents UUID/version/SHA does not match the requested DocRef")
    return dict(row)


def _pdf_path(files_dir: str | Path, file_name: str | None) -> Path:
    root = Path(files_dir).resolve(strict=True)
    if not root.is_dir() or not file_name or Path(file_name).is_absolute():
        raise IngestionError("A registered relative PDF file_name and storage directory are required")
    path = (root / file_name).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() != ".pdf":
        raise IngestionError("Registered file must be a PDF inside the storage directory")
    return path


def ingest_document(engine: Engine, ref: DocRefLike, files_dir: str | Path, *,
                    expected_database: str) -> IngestionResult:
    """Replace one current ID/SHA atomically; retain every other hash's pages.

    Parsing runs outside the write transaction. The document row lock serializes
    writers and metadata updates; metadata and actual PDF bytes are checked again
    after acquiring it. Identical page content/version is a no-op, even parsed_at.
    """
    ref = checked_ref(ref)
    with engine.connect() as conn:
        _check_database(conn, expected_database)
        source = _source(conn, ref)
    path = _pdf_path(files_dir, source["file_name"])
    if sha256_bytes(path.read_bytes()) != ref.sha256:
        raise IngestionError("Actual PDF SHA does not match documents.sha256")
    parsed = PdfPageService(InMemoryPageStore()).parse_document(path, ref.document_id, ref.version)
    data = path.read_bytes()
    if sha256_bytes(data) != ref.sha256 or Path(parsed.source_path).resolve() != path:
        raise IngestionError("PDF changed during parsing or parser returned a different source")
    # Inspect page count only; text extraction is exclusively the existing parser's job.
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        page_count = pdf.page_count
    parsed_at = validate_pages(parsed, ref, page_count)
    expected = [(p.page, p.text, p.parser_version) for p in parsed.pages]
    params = {"id": ref.document_id, "sha": ref.sha256}
    with engine.begin() as conn:
        _check_database(conn, expected_database)
        current = _source(conn, ref, lock=True)
        if current != source:
            raise IngestionError("Document metadata changed during parsing; retry with a fresh DocRef")
        if _pdf_path(files_dir, current["file_name"]) != path or sha256_bytes(path.read_bytes()) != ref.sha256:
            raise IngestionError("PDF changed before the locked write")
        rows = conn.execute(text(
            "SELECT page, text, parser_version FROM public.document_pages "
            "WHERE document_id=:id AND document_sha256=:sha ORDER BY page"
        ), params).all()
        status = "unchanged"
        if [tuple(row) for row in rows] != expected:
            conn.execute(text(
                "DELETE FROM public.document_pages WHERE document_id=:id AND document_sha256=:sha"
            ), params)
            conn.execute(text(
                "INSERT INTO public.document_pages "
                "(document_id, document_sha256, page, text, parser_version, parsed_at) "
                "VALUES (:id, :sha, :page, :text, :parser_version, :parsed_at)"
            ), [{**params, "page": p.page, "text": p.text, "parser_version": p.parser_version,
                 "parsed_at": parsed_at} for p in parsed.pages])
            status = "written"
    return IngestionResult(ref.document_id, ref.sha256, page_count, parsed.parser_version, status)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url-env", required=True, help="Environment variable containing the target URL")
    parser.add_argument("--database-name", required=True, help="Must match SELECT current_database()")
    parser.add_argument("--storage-dir", required=True, type=Path)
    parser.add_argument("--document-id", required=True, type=uuid.UUID)
    parser.add_argument("--version", required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    url = os.environ.get(args.database_url_env)
    if not url:
        parser.error("The explicitly selected database URL environment variable is empty")
    ref = checked_ref(DocRef(args.document_id, args.version, args.sha256))
    engine = create_engine(url, hide_parameters=True)
    try:
        result = ingest_document(engine, ref, args.storage_dir, expected_database=args.database_name)
        print(json.dumps({**result.__dict__, "document_id": str(result.document_id)}))
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
