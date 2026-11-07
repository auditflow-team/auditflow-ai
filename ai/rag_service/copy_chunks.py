"""Copy the stored STEP 1 search corpus into an EMPTY test/E2E database. No re-embedding. Dry run by default.

    PYTHONPATH=ai;backend python -m rag_service.copy_chunks --env-file .env.rag-local \
        --source-url-env RAG_STRUCTURE_DATABASE_URL --target-url-env E2E_DATABASE_URL \
        --expect-target-db auditflow_e2e            # dry run: checks only
        [--execute]                                  # writes, in one transaction

Checks before anything is written (any failure aborts; nothing is changed):
- Source: read-only transaction, database name ``auditflow_rag_structure`` (or its ``_test_`` variant), every row of
  ``document_chunks`` has the stored model tag (``rag_service.compat.KNOWN_CORPORA``) and the chunker version,
  no stale rows (chunk hash = current ``documents.sha256``), every vector has ``EMBEDDING_DIM`` dimensions.
- Target: ``current_database()`` equals ``--expect-target-db`` and that name ends with ``_e2e`` (this tool only feeds
  E2E databases), it is not the source database, and its ``document_chunks`` table is empty.
- Document mapping: every source document exists in the target ``documents`` with the same id, doc_key, version and
  sha256 (``scripts.seed_documents`` derives ids from doc_key and hashes the same PDFs).
Write: lock ``document_chunks``, re-check it is empty, insert all rows (ids kept), then verify the row count and a
fingerprint against the source before committing; otherwise roll back.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys

import numpy as np
from sqlalchemy import create_engine, text

from rag_service.compat import KNOWN_CORPORA

SOURCE_DATABASES = frozenset({"auditflow_rag_structure", "auditflow_rag_test_structure"})
CHUNKER_VERSION = "structure-v1-800"
EMBEDDING_DIM = 1024
TARGET_SUFFIX = "_e2e"
COLUMNS = ("id", "document_id", "document_sha256", "chunk_index", "page_start", "page_end", "section_path", "text",
           "index_text", "embedding", "embedding_model", "chunker_version")


class CopyRefused(RuntimeError):
    """A check failed. Nothing was written."""


@dataclass(frozen=True)
class SourceCorpus:
    database: str
    model_tag: str
    chunker_version: str
    rows: tuple[dict, ...]  # COLUMNS; embedding as pgvector text "[...]"
    documents: dict  # document_id(str) -> (doc_key, version, sha256)

    @property
    def fingerprint(self) -> str:
        return _fingerprint((str(r["id"]), r["document_sha256"], r["embedding"]) for r in self.rows)


def _vector_key(embedding_text: str) -> str:
    """pgvector stores float4: compare vectors at float32 precision, not by their text form."""
    return hashlib.sha256(np.asarray(json.loads(embedding_text), dtype=np.float32).tobytes()).hexdigest()


def _fingerprint(items) -> str:
    digest = hashlib.sha256()
    for row_id, sha, embedding in sorted(items):
        digest.update(f"{row_id}|{sha}|{_vector_key(embedding)}".encode())
    return digest.hexdigest()


def _read_only(conn) -> None:
    conn.execute(text("SET TRANSACTION READ ONLY"))
    if conn.execute(text("SHOW transaction_read_only")).scalar_one() != "on":
        raise CopyRefused("Source connection is not read-only")


def read_source(engine, model_tag: str, chunker_version: str = CHUNKER_VERSION) -> SourceCorpus:
    if model_tag not in KNOWN_CORPORA:
        raise CopyRefused(f"Unknown stored corpus tag: {model_tag!r}")
    with engine.connect() as conn:
        _read_only(conn)
        database = conn.execute(text("SELECT current_database()")).scalar_one()
        if database not in SOURCE_DATABASES:
            raise CopyRefused(f"Source database {database!r} is not a STEP 1 structure experiment database")
        total = conn.execute(text("SELECT count(*) FROM document_chunks")).scalar_one()
        foreign = conn.execute(text("SELECT count(*) FROM document_chunks WHERE embedding_model <> :m OR chunker_version <> :v"),
                               {"m": model_tag, "v": chunker_version}).scalar_one()
        stale = conn.execute(text("SELECT count(*) FROM document_chunks c JOIN documents d ON d.id = c.document_id "
                                  "WHERE d.sha256 IS DISTINCT FROM c.document_sha256")).scalar_one()
        bad_dims = conn.execute(text("SELECT count(*) FROM document_chunks WHERE vector_dims(embedding) <> :d"),
                                {"d": EMBEDDING_DIM}).scalar_one()
        rows = conn.execute(text(f"SELECT {', '.join(c if c != 'embedding' else 'embedding::text AS embedding' for c in COLUMNS)} "
                                 "FROM document_chunks ORDER BY document_id, chunk_index")).mappings().all()
        docs = conn.execute(text("SELECT d.id::text, d.doc_key, d.version, d.sha256 FROM documents d "
                                 "WHERE d.id IN (SELECT DISTINCT document_id FROM document_chunks)")).all()
        conn.rollback()
    problems = []
    if not total:
        problems.append("source has no chunks")
    if foreign:
        problems.append(f"{foreign} rows with another model tag / chunker version")
    if stale:
        problems.append(f"{stale} stale rows (chunk hash differs from documents.sha256)")
    if bad_dims:
        problems.append(f"{bad_dims} vectors without {EMBEDDING_DIM} dimensions")
    if problems:
        raise CopyRefused("Source refused: " + "; ".join(problems))
    return SourceCorpus(database, model_tag, chunker_version, tuple(dict(r) for r in rows),
                        {d[0]: (d[1], d[2], d[3]) for d in docs})


def check_target(conn, source: SourceCorpus, expect_db: str, *, suffix: str = TARGET_SUFFIX) -> None:
    database = conn.execute(text("SELECT current_database()")).scalar_one()
    if database != expect_db:
        raise CopyRefused(f"Target database is {database!r}, expected {expect_db!r}")
    if suffix and not database.endswith(suffix):
        raise CopyRefused(f"Target database {database!r} is not an E2E database (*{suffix})")
    if database == source.database:
        raise CopyRefused("Target is the source database")
    existing = conn.execute(text("SELECT count(*) FROM document_chunks")).scalar_one()
    if existing:
        raise CopyRefused(f"Target document_chunks is not empty ({existing} rows); refusing to overwrite or mix")
    target_docs = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
        text("SELECT id::text, doc_key, version, sha256 FROM documents")).all()}
    missing = sorted(d for d in source.documents if d not in target_docs)
    differ = sorted(d for d in source.documents if d in target_docs and target_docs[d] != source.documents[d])
    if missing or differ:
        raise CopyRefused(f"Document mapping refused: {len(missing)} source documents missing in target, "
                          f"{len(differ)} with a different doc_key/version/sha256 (e.g. {(missing + differ)[:3]})")


def copy_chunks(target_engine, source: SourceCorpus, expect_db: str, *, execute: bool = False,
                suffix: str = TARGET_SUFFIX) -> dict:
    with target_engine.connect() as conn:
        with conn.begin():
            check_target(conn, source, expect_db, suffix=suffix)
            if not execute:
                return {"mode": "dry-run", "would_copy": len(source.rows), "documents": len(source.documents),
                        "target": expect_db}
            conn.execute(text("LOCK TABLE document_chunks IN EXCLUSIVE MODE"))
            check_target(conn, source, expect_db, suffix=suffix)  # nobody wrote meanwhile
            conn.execute(text(
                f"INSERT INTO document_chunks ({', '.join(COLUMNS)}) VALUES "
                f"({', '.join(':' + c if c != 'embedding' else 'CAST(:embedding AS vector)' for c in COLUMNS)})"),
                list(source.rows))
            copied = conn.execute(text("SELECT id::text, document_sha256, embedding::text FROM document_chunks")).all()
            if len(copied) != len(source.rows) or _fingerprint((r[0], r[1], r[2]) for r in copied) != source.fingerprint:
                raise CopyRefused("Copied rows do not match the source (count / fingerprint); rolled back")
    return {"mode": "executed", "copied": len(source.rows), "documents": len(source.documents), "target": expect_db,
            "fingerprint": source.fingerprint[:16]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--source-url-env", required=True)
    parser.add_argument("--target-url-env", required=True)
    parser.add_argument("--expect-target-db", required=True)
    parser.add_argument("--model-tag", default=next(iter(KNOWN_CORPORA)))
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)
    if args.env_file:
        for line in args.env_file.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())
    source_engine = create_engine(os.environ[args.source_url_env], hide_parameters=True,
                                  connect_args={"options": "-c default_transaction_read_only=on"})
    target_engine = create_engine(os.environ[args.target_url_env], hide_parameters=True)
    try:
        source = read_source(source_engine, args.model_tag)
        print({"source": source.database, "chunks": len(source.rows), "documents": len(source.documents),
               "model_tag": source.model_tag, "chunker_version": source.chunker_version,
               "fingerprint": source.fingerprint[:16]})
        print(copy_chunks(target_engine, source, args.expect_target_db, execute=args.execute))
    except CopyRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    finally:
        source_engine.dispose()
        target_engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
