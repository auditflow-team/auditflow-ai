"""Real PostgreSQL/pgvector tests; only newly created test documents are cleaned up."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
import uuid

import numpy as np
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from chunker import structure_chunks
from pdf_parser import DocRef, ParsedPage
from rag_step1.embedding import EmbeddingSpec
from rag_step1.pipeline import index_document
from rag_step1.store import ChunkStore, DocumentSource, StaleDocument


@pytest.fixture
def store():
    url = os.environ.get("RAG_TEST_STRUCTURE_DATABASE_URL")
    if not url:
        pytest.skip("Requires an explicitly provisioned auditflow_rag_test_structure database")
    instance = ChunkStore(url, "structure")
    yield instance
    instance.engine.dispose()


@pytest.fixture
def document(store):
    source = DocumentSource(uuid.uuid4(), f"TEST-{uuid.uuid4().hex[:12]}", "v1.0", "a" * 64)
    with store.engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO documents (id,doc_key,document_number,version,title,document_type,
              approval_status,owner_department,disclosure_class,raw_metadata,sha256)
            VALUES (:id,:key,:key,'v1.0','test','SOP','APPROVED','QA','AUDIT_DISCLOSABLE','{}',:sha)
        """), {"id": source.document_id, "key": source.doc_key, "sha": source.sha256})
    yield source
    with store.engine.begin() as conn:
        conn.execute(text("DELETE FROM document_chunks WHERE document_id=:id"), {"id": source.document_id})
        conn.execute(text("DELETE FROM documents WHERE id=:id"), {"id": source.document_id})


def pages_for(source):
    return [ParsedPage(DocRef(source.document_id, source.version, source.sha256), 1,
                       "DOC-990 | SOP-1 | v1.0\n\n1. 목적\n\nP-01 L-2507 CHG-2507 원문\n", "test")]


class FakeEmbedder:
    """Test double only. Real BGE inference is separately exercised by the corpus run."""
    spec = EmbeddingSpec("a" * 40)

    def __init__(self):
        self.inputs = []

    def encode(self, texts):
        self.inputs.extend(texts)
        return np.full((len(texts), 1024), 1 / 32, dtype=np.float32)


def test_actual_pgvector_roundtrip_idempotency_and_no_label_input(store, document, monkeypatch):
    import openpyxl
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **kw: pytest.fail("Indexing read a workbook"))
    pages = pages_for(document)
    embedder = FakeEmbedder()
    first = index_document(store, embedder, document, pages)
    second = index_document(store, embedder, document, pages)
    assert first["status"] == "written" and second["status"] == "skipped"
    chunks = structure_chunks(pages)
    assert embedder.inputs == [c.index_text for c in chunks]  # no query/labels/metadata additions
    rows = [r for r in store.current_rows(embedder.spec.model_tag) if r["document_id"] == document.document_id]
    assert len(rows) == len(chunks)
    assert rows[0]["page_start"] == rows[0]["page_end"] == 1
    assert rows[0]["section_path"] == chunks[0].section_path
    assert rows[0]["embedding"].startswith("[0.03125,")


def test_stored_text_is_unmodified_source_and_index_text_is_separate(store, document):
    pages = pages_for(document)
    index_document(store, FakeEmbedder(), document, pages)
    chunks = structure_chunks(pages)
    with store.engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT text,index_text FROM document_chunks WHERE document_id=:id ORDER BY chunk_index
        """), {"id": document.document_id}).all()
    assert [r.text for r in rows] == [c.text for c in chunks]
    assert [r.index_text for r in rows] == [c.index_text for c in chunks]
    assert "".join(r.text for r in rows) == "".join(p.text for p in pages)  # byte-for-byte source


def test_hash_change_hides_old_rows_and_replaces_atomically(store, document):
    embedder = FakeEmbedder()
    index_document(store, embedder, document, pages_for(document))
    changed = replace(document, sha256="b" * 64)
    with store.engine.begin() as conn:
        conn.execute(text("UPDATE documents SET sha256=:sha WHERE id=:id"),
                     {"id": document.document_id, "sha": changed.sha256})
    assert not [r for r in store.current_rows(embedder.spec.model_tag) if r["document_id"] == document.document_id]
    with pytest.raises(StaleDocument):
        old_chunks = structure_chunks(pages_for(document))
        store.replace(document, old_chunks, np.ones((len(old_chunks), 1024)), embedder.spec.model_tag)
    index_document(store, embedder, changed, pages_for(changed))
    with store.engine.connect() as conn:
        hashes = conn.execute(text("SELECT DISTINCT document_sha256 FROM document_chunks WHERE document_id=:id"),
                              {"id": document.document_id}).scalars().all()
    assert hashes == [changed.sha256]


def test_inference_and_database_failure_leave_previous_rows_and_retry_recovers(store, document, monkeypatch):
    embedder = FakeEmbedder()
    pages = pages_for(document)
    index_document(store, embedder, document, pages)
    chunks = structure_chunks(pages)
    before = store.current_rows(embedder.spec.model_tag)
    new_tag = EmbeddingSpec("b" * 40).model_tag
    original = store._insert

    def fail_after_insert(*args):
        original(*args)
        args[0].execute(text("SELECT 1/0"))  # actual PostgreSQL transaction failure after insert

    monkeypatch.setattr(store, "_insert", fail_after_insert)
    with pytest.raises(DBAPIError):
        store.replace(document, chunks, np.ones((len(chunks), 1024)), new_tag)
    assert store.current_rows(embedder.spec.model_tag) == before
    monkeypatch.setattr(store, "_insert", original)

    class Broken(FakeEmbedder):
        spec = EmbeddingSpec("b" * 40)

        def encode(self, texts):
            raise RuntimeError("simulated inference failure")

    with pytest.raises(RuntimeError):
        index_document(store, Broken(), document, pages)
    assert store.current_rows(embedder.spec.model_tag) == before
    assert store.replace(document, chunks, np.ones((len(chunks), 1024)), new_tag) == "written"
    assert store.complete(document, chunks, new_tag)


def test_concurrent_reruns_write_once(store, document):
    chunks = structure_chunks(pages_for(document))
    vectors = np.ones((len(chunks), 1024))
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: store.replace(document, chunks, vectors, FakeEmbedder.spec.model_tag), range(2)))
    assert sorted(outcomes) == ["skipped", "written"]
    assert store.complete(document, chunks, FakeEmbedder.spec.model_tag)


def test_experiment_and_malformed_vector_rejected_without_deleting(store, document):
    chunks = structure_chunks(pages_for(document))
    index_document(store, FakeEmbedder(), document, pages_for(document))
    with pytest.raises(ValueError):
        store.replace(document, chunks, np.ones((len(chunks), 1023)), FakeEmbedder.spec.model_tag)
    assert store.complete(document, chunks, FakeEmbedder.spec.model_tag)
    with pytest.raises(ValueError, match="mismatched"):
        ChunkStore(os.environ["RAG_TEST_STRUCTURE_DATABASE_URL"], "fixed")
    with pytest.raises(ValueError, match="mismatch"):
        store.replace(document, [replace(c, chunker_version="fixed-v1-500") for c in chunks],
                      np.ones((len(chunks), 1024)), FakeEmbedder.spec.model_tag)


def test_production_url_rejected_before_connecting(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Must not even connect to a production database")
    monkeypatch.setattr("rag_step1.store.create_engine", forbidden)
    with pytest.raises(ValueError, match="non-isolated"):
        ChunkStore("postgresql+psycopg://localhost/auditflow", "structure")
