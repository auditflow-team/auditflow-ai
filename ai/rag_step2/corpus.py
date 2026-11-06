"""Read-only loader for one STEP 1 experiment database.

Uses the same guard as ``rag_step1.store.ChunkStore.current_rows``: only chunks whose
``document_sha256`` equals the current ``documents.sha256`` and whose embedding model and
chunker version match. The session is opened with ``default_transaction_read_only=on``,
so any accidental write fails inside PostgreSQL.
"""

from dataclasses import dataclass
import json
import uuid

import numpy as np
from sqlalchemy import create_engine, text

from rag_step1.embedding import validate_vectors
from rag_step1.local_db import require_isolated_url
from rag_step1.store import EXPERIMENTS


@dataclass(frozen=True)
class DocRef:
    document_id: uuid.UUID
    version: str
    sha256: str


@dataclass(frozen=True)
class CorpusDocument:
    ref: DocRef
    doc_key: str
    title: str
    product_code: str | None
    lot_code: str | None
    change_number: str | None
    # Search-side metadata (E4 contextual indexing). Never approval status, disclosure class or dates.
    document_number: str | None = None
    document_type: str | None = None
    evidence_type_code: str | None = None


@dataclass(frozen=True)
class CorpusChunk:
    document: CorpusDocument
    chunk_index: int
    page_start: int
    page_end: int
    section_path: str | None
    text: str  # unmodified source span (snippets)
    index_text: str  # what STEP 1 embedded (BM25 uses the same field)


@dataclass(frozen=True)
class Corpus:
    experiment: str
    chunker_version: str
    model_tag: str
    chunks: tuple[CorpusChunk, ...]
    vectors: np.ndarray  # row i belongs to chunks[i]


def read_only_engine(url: str, experiment: str):
    parsed = require_isolated_url(url, experiment)  # rejects non-experiment DB names before connecting
    return create_engine(parsed, hide_parameters=True, pool_pre_ping=True,
                         connect_args={"options": "-c default_transaction_read_only=on"})


def load_corpus(url: str, experiment: str, model_tag: str) -> Corpus:
    if experiment not in EXPERIMENTS:
        raise ValueError("Unknown experiment")
    chunker_version = EXPERIMENTS[experiment]
    engine = read_only_engine(url, experiment)
    try:
        with engine.connect() as conn:
            if conn.execute(text("SHOW transaction_read_only")).scalar_one() != "on":
                raise RuntimeError("Corpus session is not read-only")
            database = conn.execute(text("SELECT current_database()")).scalar_one()
            if database not in (f"auditflow_rag_{experiment}", f"auditflow_rag_test_{experiment}"):
                raise ValueError("Refusing a non-isolated/mismatched experiment database")
            rows = conn.execute(text("""
                SELECT d.id, d.doc_key, d.version, d.sha256, d.title,
                       d.product_code, d.lot_code, d.change_number,
                       d.document_number, d.document_type, d.evidence_type_code,
                       c.chunk_index, c.page_start, c.page_end, c.section_path, c.text, c.index_text,
                       c.embedding::text AS embedding
                FROM public.document_chunks c JOIN public.documents d
                  ON d.id = c.document_id AND d.sha256 = c.document_sha256
                WHERE c.chunker_version = :version AND c.embedding_model = :model
                ORDER BY d.doc_key, c.chunk_index
            """), {"version": chunker_version, "model": model_tag}).mappings().all()
            total = conn.execute(text("SELECT count(*) FROM public.document_chunks")).scalar_one()
    finally:
        engine.dispose()
    if not rows:
        raise ValueError("No current chunks for this model tag / chunker version")
    if total != len(rows):
        raise ValueError("Database contains stale, model-mismatched or foreign-experiment chunks")
    documents: dict[uuid.UUID, CorpusDocument] = {}
    chunks = []
    for r in rows:
        document = documents.setdefault(r["id"], CorpusDocument(
            DocRef(r["id"], r["version"], r["sha256"]), r["doc_key"], r["title"],
            r["product_code"], r["lot_code"], r["change_number"],
            r["document_number"], r["document_type"], r["evidence_type_code"]))
        chunks.append(CorpusChunk(document, r["chunk_index"], r["page_start"], r["page_end"],
                                  r["section_path"], r["text"], r["index_text"]))
    vectors = validate_vectors([json.loads(r["embedding"]) for r in rows], len(rows))
    return Corpus(experiment, chunker_version, model_tag, tuple(chunks), vectors)
