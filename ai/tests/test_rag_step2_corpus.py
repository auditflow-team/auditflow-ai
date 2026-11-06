"""Real PostgreSQL: STEP 2 corpus loader is read-only and uses the STEP 1 hash/model guard.

Runs only against the dedicated test DB; temporary rows are written through the STEP 1 store
(test fixture only) and removed afterwards.
"""

import os
import uuid

import numpy as np
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from chunker import structure_chunks
from pdf_parser import DocRef as ParsedDocRef, ParsedPage
from rag_step1.embedding import EmbeddingSpec
from rag_step1.store import ChunkStore, DocumentSource
from rag_step2.corpus import load_corpus, read_only_engine

TAG = EmbeddingSpec("c" * 40).model_tag


@pytest.fixture
def url():
    value = os.environ.get("RAG_TEST_STRUCTURE_DATABASE_URL")
    if not value:
        pytest.skip("Requires an explicitly provisioned auditflow_rag_test_structure database")
    return value


@pytest.fixture
def indexed(url):
    store = ChunkStore(url, "structure")
    source = DocumentSource(uuid.uuid4(), f"TEST-{uuid.uuid4().hex[:12]}", "v1.0", "d" * 64)
    with store.engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO documents (id,doc_key,document_number,version,title,document_type,approval_status,
              owner_department,disclosure_class,raw_metadata,sha256,change_number)
            VALUES (:id,:key,:key,'v1.0','step2 test','SOP','APPROVED','QA','AUDIT_DISCLOSABLE','{}',:sha,'CHG-2507')
        """), {"id": source.document_id, "key": source.doc_key, "sha": source.sha256})
    pages = [ParsedPage(ParsedDocRef(source.document_id, source.version, source.sha256), 1,
                        "DOC-990 | SOP-1 | v1.0\n\n1. 목적\n\nCHG-2507 변경 원문\n", "test")]
    chunks = structure_chunks(pages)
    store.replace(source, chunks, np.full((len(chunks), 1024), 1 / 32), TAG)
    yield source, chunks
    with store.engine.begin() as conn:
        conn.execute(text("DELETE FROM document_chunks WHERE document_id=:id"), {"id": source.document_id})
        conn.execute(text("DELETE FROM documents WHERE id=:id"), {"id": source.document_id})
    store.engine.dispose()


def test_loads_current_chunks_with_scope_and_source_text(url, indexed):
    source, chunks = indexed
    corpus = load_corpus(url, "structure", TAG)
    mine = [c for c in corpus.chunks if c.document.ref.document_id == source.document_id]
    assert [c.text for c in mine] == [c.text for c in chunks]
    assert [c.index_text for c in mine] == [c.index_text for c in chunks]
    assert mine[0].document.change_number == "CHG-2507" and mine[0].document.ref.sha256 == source.sha256
    assert corpus.vectors.shape == (len(corpus.chunks), 1024)


def test_hash_change_or_other_model_is_refused(url, indexed):
    source, _ = indexed
    with pytest.raises(ValueError, match="No current chunks"):
        load_corpus(url, "structure", EmbeddingSpec("e" * 40).model_tag)
    with ChunkStore(url, "structure").engine.begin() as conn:  # fixture-only write in the test DB
        conn.execute(text("UPDATE documents SET sha256=:sha WHERE id=:id"), {"sha": "f" * 64, "id": source.document_id})
    with pytest.raises(ValueError):
        load_corpus(url, "structure", TAG)


def test_session_rejects_writes(url):
    engine = read_only_engine(url, "structure")
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SHOW transaction_read_only")).scalar_one() == "on"
            with pytest.raises(DBAPIError, match="read-only"):
                conn.execute(text("UPDATE documents SET title = title WHERE false"))
    finally:
        engine.dispose()


def test_non_experiment_url_rejected_before_connecting(monkeypatch):
    monkeypatch.setattr("rag_step2.corpus.create_engine", lambda *a, **k: pytest.fail("must not connect"))
    with pytest.raises(ValueError, match="non-isolated"):
        load_corpus("postgresql+psycopg://localhost/auditflow", "structure", TAG)
