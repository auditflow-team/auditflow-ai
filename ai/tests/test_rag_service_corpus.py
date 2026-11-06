"""Operational corpus loader on real PostgreSQL (RAG test DB only): read-only, current-hash rows, cache.

Temporary rows are written through the STEP 1 store (test fixture only) and removed afterwards.
The loader under test never writes; the experiment-DB URL guard is not involved or relaxed.
"""

import os
import uuid

import numpy as np
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from chunker import structure_chunks
from pdf_parser import DocRef as ParsedRef, ParsedPage
from rag_step1.embedding import EmbeddingSpec
from rag_step1.store import ChunkStore, DocumentSource
from rag_service.corpus import CorpusCache, CorpusUnavailable, _read_only, load_operational_corpus

TAG = EmbeddingSpec("d" * 40).model_tag
VERSION = "structure-v1-800"


@pytest.fixture
def url():
    value = os.environ.get("RAG_TEST_STRUCTURE_DATABASE_URL")
    if not value:
        pytest.skip("Requires an explicitly provisioned auditflow_rag_test_structure database")
    assert make_url(value).database == "auditflow_rag_test_structure"
    return value


@pytest.fixture
def engine(url):
    e = create_engine(url, hide_parameters=True)
    yield e
    e.dispose()


def _insert(store, sha, change):
    source = DocumentSource(uuid.uuid4(), f"TEST-{uuid.uuid4().hex[:12]}", "v1.0", sha)
    with store.engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO documents (id,doc_key,document_number,version,title,document_type,approval_status,
              owner_department,disclosure_class,raw_metadata,sha256,change_number)
            VALUES (:id,:key,:key,'v1.0','svc test','SOP','APPROVED','QA','AUDIT_DISCLOSABLE','{}',:sha,:chg)
        """), {"id": source.document_id, "key": source.doc_key, "sha": sha, "chg": change})
    pages = [ParsedPage(ParsedRef(source.document_id, "v1.0", sha), 1, "1. 목적\n\nCHG-2507 원문\n", "t")]
    chunks = structure_chunks(pages)
    store.replace(source, chunks, np.full((len(chunks), 1024), 1 / 32), TAG)
    return source, chunks


@pytest.fixture
def two_docs(url):
    store = ChunkStore(url, "structure")
    docs = [_insert(store, "1" * 64, "CHG-2507"), _insert(store, "2" * 64, None)]
    yield store, docs
    with store.engine.begin() as conn:
        for source, _ in docs:
            conn.execute(text("DELETE FROM document_chunks WHERE document_id=:id"), {"id": source.document_id})
            conn.execute(text("DELETE FROM documents WHERE id=:id"), {"id": source.document_id})
    store.engine.dispose()


def test_loads_current_rows_with_docref_scope_and_source_text(engine, two_docs):
    _, docs = two_docs
    corpus, info = load_operational_corpus(engine, TAG, VERSION)
    assert info.documents == 2 and info.chunks == len(corpus.chunks) == sum(len(c) for _, c in docs)
    by_id = {c.document.ref.document_id: c for c in corpus.chunks}
    source, chunks = docs[0]
    loaded = by_id[source.document_id]
    assert loaded.document.ref == type(loaded.document.ref)(source.document_id, "v1.0", "1" * 64)
    assert loaded.document.change_number == "CHG-2507" and loaded.text == chunks[0].text
    assert corpus.vectors.shape == (len(corpus.chunks), 1024)


def test_older_hash_rows_are_excluded_and_counted(engine, two_docs):
    store, docs = two_docs
    with store.engine.begin() as conn:  # fixture-only write: simulate a re-seeded PDF (hash changed)
        conn.execute(text("UPDATE documents SET sha256=:s WHERE id=:id"), {"s": "3" * 64, "id": docs[1][0].document_id})
    corpus, info = load_operational_corpus(engine, TAG, VERSION)
    assert {c.document.ref.document_id for c in corpus.chunks} == {docs[0][0].document_id}
    assert info.excluded_stale_or_foreign_rows == len(docs[1][1])


def test_unconfigured_or_unknown_model_is_unavailable(engine, two_docs):
    with pytest.raises(CorpusUnavailable):
        load_operational_corpus(engine, "", VERSION)
    with pytest.raises(CorpusUnavailable, match="No current chunks"):
        load_operational_corpus(engine, EmbeddingSpec("e" * 40).model_tag, VERSION)


def test_loader_connection_is_read_only(engine):
    with engine.connect() as conn:
        _read_only(conn)
        with pytest.raises(DBAPIError, match="read-only"):
            conn.execute(text("UPDATE documents SET title = title WHERE false"))


def test_cache_reloads_only_when_current_rows_change(engine, two_docs):
    store, docs = two_docs
    builds = []
    cache = CorpusCache(engine, TAG, VERSION, build=lambda corpus: builds.append(corpus) or corpus)
    first, _ = cache.get()
    again, _ = cache.get()
    assert first is again and len(builds) == 1
    with store.engine.begin() as conn:
        conn.execute(text("UPDATE documents SET sha256=:s WHERE id=:id"), {"s": "4" * 64, "id": docs[1][0].document_id})
    changed, info = cache.get()
    assert len(builds) == 2 and info.documents == 1 and changed is not first
