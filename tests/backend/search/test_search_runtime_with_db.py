"""Search runtime against a real migrated test DB (TEST_DATABASE_URL; CI: throwaway pgvector):
the compatibility gate re-runs on every CorpusCache reload and fails closed, and the documents locator.

Only the encoder is a test double (FakeQueryEncoder returning the stored vectors); no model is loaded.
"""

from dataclasses import asdict
import uuid

import numpy as np
import pytest
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentChunk
from app.search.runtime import compatible_retriever_builder, document_locator
from rag_service.compat import STEP1_INDEXING_SPEC, STEP1_MODEL_TAG, CorpusConfig, EncoderIncompatible
from rag_service.corpus import CorpusCache
from rag_service.fake_encoder import FakeQueryEncoder
from rag_service.hits import AclRetriever
from rag_step1.embedding import EmbeddingSpec

CHUNKER = "structure-v1-800"
CONFIG = CorpusConfig(STEP1_MODEL_TAG, CHUNKER)
CPU_SPEC = EmbeddingSpec(**(asdict(STEP1_INDEXING_SPEC) | {"device": "cpu", "torch_version": "2.11.0+cpu"}))


def unit(seed: int) -> list[float]:
    v = np.random.default_rng(seed).standard_normal(1024)
    return (v / np.linalg.norm(v)).tolist()


def add_document(engine, n_chunks: int, seed: int) -> tuple[uuid.UUID, dict]:
    doc_id, sha = uuid.uuid4(), uuid.uuid4().hex * 2
    table = {}
    with Session(engine) as s, s.begin():
        s.add(Document(
            id=doc_id, doc_key=f"DOC-{doc_id.hex[:6]}", document_number=f"VR-{doc_id.hex[:6]}", version="v1.0",
            sha256=sha, title="t", document_type="Validation", approval_status="APPROVED", owner_department="QA",
            disclosure_class="AUDIT_DISCLOSABLE", raw_metadata={}, file_name=f"DOC-{doc_id.hex[:6]}_x.pdf",
        ))  # fmt: skip
        s.flush()
        for i in range(n_chunks):
            vec, index_text = unit(seed + i), f"index {doc_id} {i}"
            table[index_text] = vec
            s.add(DocumentChunk(document_id=doc_id, document_sha256=sha, chunk_index=i, page_start=1, page_end=1,
                                text=f"text {i}", index_text=index_text, embedding=vec, embedding_model=STEP1_MODEL_TAG,
                                chunker_version=CHUNKER))
    return doc_id, table


class Recorder(FakeQueryEncoder):
    """Counts how often the gate probes (each probe calls encode_texts once)."""


def test_gate_runs_on_first_load_and_again_on_every_reload(migrated_db):
    _, table = add_document(migrated_db, 3, seed=1)
    enc = Recorder(CPU_SPEC, lambda t: table[t])
    cache = CorpusCache(migrated_db, CONFIG.model_tag, CONFIG.chunker_version, build=compatible_retriever_builder(CONFIG, enc))

    first, info = cache.get()
    assert isinstance(first, AclRetriever) and info.chunks == 3 and len(enc.calls) == 2  # probe batch + query path
    again, _ = cache.get()
    assert again is first and len(enc.calls) == 2  # same fingerprint: no reload, no re-check

    _, more = add_document(migrated_db, 2, seed=10)  # re-index adds rows -> fingerprint changes
    table.update(more)
    reloaded, info = cache.get()
    assert reloaded is not first and info.chunks == 5 and len(enc.calls) == 4  # re-checked on reload


def test_an_incompatible_reload_fails_closed_and_never_serves_the_previous_corpus(migrated_db):
    _, table = add_document(migrated_db, 3, seed=1)
    enc = FakeQueryEncoder(CPU_SPEC, lambda t: table[t])
    cache = CorpusCache(migrated_db, CONFIG.model_tag, CONFIG.chunker_version, build=compatible_retriever_builder(CONFIG, enc))
    cache.get()

    _, more = add_document(migrated_db, 2, seed=10)
    table.update({t: unit(999) for t in more})  # the encoder no longer reproduces the stored vectors
    for _ in range(2):  # every request fails until the corpus/encoder are fixed
        with pytest.raises(EncoderIncompatible) as e:
            cache.get()
        assert e.value.reason == "PROBE_FAILED"


def test_document_locator_reads_file_name_and_version(migrated_db):
    doc_id, _ = add_document(migrated_db, 1, seed=1)
    locate = document_locator(migrated_db)
    file_name, version = locate(doc_id)
    assert file_name.endswith("_x.pdf") and version == "v1.0"
    assert locate(uuid.uuid4()) is None
