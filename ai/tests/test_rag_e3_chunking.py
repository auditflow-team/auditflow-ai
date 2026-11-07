"""E3 chunking experiment helpers: boundary metrics, in-memory corpus checks, comparison guards."""

import os
from pathlib import Path
import uuid

import numpy as np
import pytest

from chunker import fixed_size_chunks, structure_chunks
from conftest import make_pdf
from pdf_parser import DocRef as ParsedRef, ParsedPage
from rag_step1.gold import GoldQuery
from rag_step1.store import StaleDocument
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from rag_step2.retriever import Retriever
from rag_e3.boundaries import boundary_metrics, document_marks
from rag_e3.experiment import FIXED_MATCHED_SIZE, changes, run_arm, size_stats, top5_agreement
from rag_e3.memory_corpus import Source, compare_corpora, parse_sources

TEXT = (
    "1. 목적\n\n"
    "목적 문장이다. 승인된 조건에서만 적용한다.\n\n"
    "2. 판정 기준\n\n"
    "항목          기준             결과\n\n"
    "함량          95.0-105.0%      적합\n\n"
    "수분          0.5% 이하        적합\n\n"
    "3. 결론\n\n"
    "모든 항목이 기준에 적합하다.\n"
)


def pages(text=TEXT):
    return [ParsedPage(ParsedRef(uuid.uuid4(), "v1.0", "a" * 64), 1, text, "test")]


def test_marks_find_headings_one_table_and_its_rows():
    p = pages()
    marks = document_marks(p)
    assert len(marks.headings) == 3 and len(marks.tables) == 1 and len(marks.rows) == 3
    s, e = marks.tables[0]
    assert TEXT[s:e].startswith("항목") and TEXT[s:e].rstrip().endswith("적합")


def test_structure_keeps_table_and_sections_fixed_cuts_them():
    p = pages()
    marks = [document_marks(p)]
    structure = boundary_metrics(marks, [structure_chunks(p)])
    assert structure["tables_split"] == 0 and structure["table_rows_cut"] == 0
    assert structure["chunks_with_inner_heading"] == 0
    fixed = boundary_metrics(marks, [fixed_size_chunks(p, size=40)])
    assert fixed["tables_split"] == 1 and fixed["table_rows_cut"] >= 1 and fixed["chunks_with_inner_heading"] >= 1
    assert fixed["tables"] == structure["tables"] == 1  # same reference marks for both chunkers


def doc(key):
    return CorpusDocument(DocRef(uuid.uuid5(uuid.NAMESPACE_URL, key), "v1.0", "b" * 64), key, key, None, None, None)


def corpus(vectors, order=(0, 1)):
    d = [doc("DOC-001"), doc("DOC-002")]
    chunks = tuple(CorpusChunk(d[i], 0, 1, 1, None, f"원문 {i}", f"색인 {i}") for i in order)
    return Corpus("x", "v", "tag", chunks, np.asarray(vectors, dtype=np.float32))


def test_compare_corpora_reports_equality_and_cosine():
    a = corpus([[1, 0], [0, 1]])
    same = compare_corpora(a, corpus([[1, 0], [0, 1]]))
    assert same["same_chunk_keys"] and same["text_equal"] and same["index_text_equal"]
    assert same["cosine_min"] == pytest.approx(1.0) and same["rows_below_0.9999"] == 0
    drift = compare_corpora(a, corpus([[1, 0], [0.1, 1]]))
    assert drift["rows_below_0.9999"] == 1
    assert compare_corpora(a, corpus([[1, 0], [0, 1]], order=(1, 0)))["same_chunk_keys"] is False


def cond(rows):
    return {"metrics": {"Recall@5": 0}, "queries": [
        {"query_id": k, "returned": ret, "recall@5": r, "mrr@5": r, "ndcg@5": r} for k, ret, r in rows]}


def test_changes_and_top5_agreement():
    base = cond([("G1", ["a"], 1.0), ("G2", ["b"], 0.0), ("G3", ["c"], 0.5)])
    other = cond([("G1", ["x"], 0.0), ("G2", ["b"], 1.0), ("G3", ["c"], 0.5)])
    ch = changes(base, other)["recall@5"]
    assert ch == {"improved": ["G2"], "worsened": ["G1"], "unchanged": 1}
    agree = top5_agreement(base, other)
    assert agree["identical_top5"] == 2 and agree["differing"] == ["G1"]
    with pytest.raises(ValueError):
        changes(base, cond([("G1", ["a"], 1.0)]))


def test_size_stats_alignment_and_preregistered_size():
    chunks = [structure_chunks(pages())]
    n = sum(len(c) for c in chunks)
    stats = size_stats(chunks, [10] * n)
    assert stats["chunks"] == n and stats["bge_m3_tokens_index_text"]["mean"] == 10
    with pytest.raises(ValueError):
        size_stats(chunks, [10] * (n + 1))
    assert FIXED_MATCHED_SIZE == 475  # fixed before the E3 run; not tuned on dev


def test_holdout_rejected_before_search():
    def must_not_encode(query):
        pytest.fail("holdout query reached the retriever")
    retriever = Retriever(corpus([[1, 0], [0, 1]]), must_not_encode)
    with pytest.raises(ValueError, match="holdout"):
        run_arm(retriever, [GoldQuery("H", "x", frozenset({"DOC-001"}), split="holdout")])


def test_pdf_hash_mismatch_stops_before_parsing(tmp_path):
    path = make_pdf(tmp_path / "DOC-001_test.pdf", ["1. Purpose\n\nSource"])
    with pytest.raises(StaleDocument):
        parse_sources([Source(doc("DOC-001"), path)])


def test_sources_are_read_only_and_match_pdf_corpus():
    url = os.environ.get("RAG_TEST_STRUCTURE_DATABASE_URL")
    if not url:
        pytest.skip("Requires an explicitly provisioned auditflow_rag_test_structure database")
    from rag_e3.memory_corpus import load_sources
    sources = load_sources(url, "structure", Path(__file__).resolve().parents[2] / "backend/dummy_data")
    keys = [s.document.doc_key for s in sources]
    assert len(sources) == 109 and keys == sorted(keys)
    assert all(s.path.name.startswith(s.document.doc_key + "_") for s in sources)
