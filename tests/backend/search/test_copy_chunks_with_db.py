"""rag_service.copy_chunks against a migrated test DB (TEST_DATABASE_URL). The source corpus is synthetic; the target
is the real schema. Every refusal must leave the target unchanged."""

import uuid

import numpy as np
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import search as _ai_path  # noqa: F401  (puts ai/ on the import path, as the search package does)
from app.db.models import Document
from rag_service.compat import STEP1_MODEL_TAG
from rag_service.copy_chunks import CopyRefused, SourceCorpus, copy_chunks, read_source

CHUNKER = "structure-v1-800"


def vec(seed: int) -> str:
    v = np.random.default_rng(seed).standard_normal(1024)
    return "[" + ",".join(f"{x:.6f}" for x in v / np.linalg.norm(v)) + "]"


def seed_documents(engine, n=2):
    docs = {}
    with Session(engine) as s, s.begin():
        for i in range(n):
            doc_id = uuid.uuid4()
            s.add(Document(id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"N-{i}", version="v1.0",
                           sha256=doc_id.hex * 2, title="t", document_type="SOP", approval_status="APPROVED",
                           owner_department="QA", disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={}))
            docs[str(doc_id)] = (f"DOC-{doc_id.hex[:6]}", "v1.0", doc_id.hex * 2)
    return docs


def source_for(docs, per_doc=2, **override):
    rows = []
    for d, (_, _, sha) in docs.items():
        for k in range(per_doc):
            rows.append({"id": uuid.uuid4(), "document_id": uuid.UUID(d), "document_sha256": sha, "chunk_index": k,
                         "page_start": 1, "page_end": 1, "section_path": None, "text": f"t{k}", "index_text": f"i{k}",
                         "embedding": vec(len(rows)), "embedding_model": STEP1_MODEL_TAG, "chunker_version": CHUNKER})
    return SourceCorpus(override.get("database", "auditflow_rag_structure"), STEP1_MODEL_TAG, CHUNKER, tuple(rows),
                        override.get("documents", docs))


def target_db(engine) -> str:
    with engine.connect() as c:
        return c.execute(text("SELECT current_database()")).scalar_one()


def chunk_count(engine) -> int:
    with engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM document_chunks")).scalar_one()


def test_a_non_e2e_target_is_refused_by_default(migrated_db):
    docs = seed_documents(migrated_db)
    with pytest.raises(CopyRefused, match="not an E2E database"):
        copy_chunks(migrated_db, source_for(docs), target_db(migrated_db), execute=True)
    assert chunk_count(migrated_db) == 0


def test_an_unexpected_target_name_is_refused(migrated_db):
    docs = seed_documents(migrated_db)
    with pytest.raises(CopyRefused, match="expected 'auditflow_e2e'"):
        copy_chunks(migrated_db, source_for(docs), "auditflow_e2e", execute=True)
    assert chunk_count(migrated_db) == 0


def test_dry_run_checks_and_writes_nothing(migrated_db):
    docs = seed_documents(migrated_db)
    result = copy_chunks(migrated_db, source_for(docs), target_db(migrated_db), suffix="")
    assert result == {"mode": "dry-run", "would_copy": 4, "documents": 2, "target": target_db(migrated_db)}
    assert chunk_count(migrated_db) == 0


def test_execute_copies_all_rows_verbatim_and_a_second_run_is_refused(migrated_db):
    docs = seed_documents(migrated_db)
    source = source_for(docs)
    result = copy_chunks(migrated_db, source, target_db(migrated_db), execute=True, suffix="")
    assert result["mode"] == "executed" and result["copied"] == 4
    with migrated_db.connect() as c:
        rows = c.execute(text("SELECT id, embedding_model, chunker_version, vector_dims(embedding) FROM document_chunks")).all()
    assert {r[0] for r in rows} == {r["id"] for r in source.rows}  # ids kept
    assert {(r[1], r[2], r[3]) for r in rows} == {(STEP1_MODEL_TAG, CHUNKER, 1024)}
    with pytest.raises(CopyRefused, match="not empty"):  # never overwrite or mix
        copy_chunks(migrated_db, source, target_db(migrated_db), execute=True, suffix="")
    assert chunk_count(migrated_db) == 4


@pytest.mark.parametrize("change", ["missing", "sha256", "version"])
def test_document_mapping_mismatch_is_refused(migrated_db, change):
    docs = seed_documents(migrated_db)
    first = next(iter(docs))
    if change == "missing":
        documents = docs | {str(uuid.uuid4()): ("DOC-x", "v1.0", "b" * 64)}
    else:
        key, ver, sha = docs[first]
        documents = docs | {first: (key, "v9.9" if change == "version" else ver, "c" * 64 if change == "sha256" else sha)}
    with pytest.raises(CopyRefused, match="Document mapping refused"):
        copy_chunks(migrated_db, source_for(docs, documents=documents), target_db(migrated_db), execute=True, suffix="")
    assert chunk_count(migrated_db) == 0


def test_the_source_database_itself_is_refused_as_target(migrated_db):
    docs = seed_documents(migrated_db)
    with pytest.raises(CopyRefused, match="Target is the source database"):
        copy_chunks(migrated_db, source_for(docs, database=target_db(migrated_db)), target_db(migrated_db),
                    execute=True, suffix="")


def test_read_source_refuses_unknown_tags_and_non_experiment_databases(migrated_db):
    with pytest.raises(CopyRefused, match="Unknown stored corpus tag"):
        read_source(migrated_db, "BAAI/bge-m3@x:y")
    with pytest.raises(CopyRefused, match="not a STEP 1 structure experiment database"):
        read_source(migrated_db, STEP1_MODEL_TAG)
