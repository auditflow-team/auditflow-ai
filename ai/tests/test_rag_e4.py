"""E4 metadata header: allowed fields only, source text untouched, arms and guards (no DB, no model)."""

from dataclasses import fields
import uuid

import numpy as np
import pytest

from rag_step1.gold import GoldQuery
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from rag_step2.retriever import Retriever
from rag_step2.scope import UNRESTRICTED
from rag_e4.enrichment import HEADER_VERSION, build_header, enriched_texts
from rag_e4.experiment import ARMS, build_retrievers, run_e4


def doc(key, number, title, change="CHG-2507", code="VALIDATION", dtype="Validation", product="P-01", lot=None):
    return CorpusDocument(DocRef(uuid.uuid5(uuid.NAMESPACE_URL, key), "v1.0", key.lower() * 8), key, title,
                          product, lot, change, number, dtype, code)


def test_header_has_only_allowed_fields_and_official_label():
    header = build_header(doc("DOC-036", "VR-0412", "원자재 RM-17 변경 Validation Report"))
    assert header == ("[문서정보] 문서번호: VR-0412 | 문서명: 원자재 RM-17 변경 Validation Report | 문서유형: Validation"
                      " | 증빙유형: VALIDATION (Validation) | 제품: P-01 | 변경번호: CHG-2507")  # NULL Lot omitted
    assert "DOC-036" not in header  # internal doc_key / Gold document IDs never enter the header
    assert HEADER_VERSION == "meta-header-v1"


def test_corpus_document_carries_no_forbidden_metadata():
    names = {f.name for f in fields(CorpusDocument)}
    assert not names & {"approval_status", "disclosure_class", "effective_from", "effective_to", "raw_metadata"}


def test_unknown_or_missing_evidence_code_and_nulls():
    assert "증빙유형: XYZ |" in build_header(doc("DOC-1", "N-1", "t", code="XYZ"))
    header = build_header(doc("DOC-2", None, "제목만", change=None, code=None, dtype=None, product=None))
    assert header == "[문서정보] 문서명: 제목만"


def make_corpus():
    a = doc("DOC-00A", "VP-0412", "Validation Protocol 계획서", code="VALIDATION")
    b = doc("DOC-00B", "SOP-1", "변경관리 절차", code="SOP", dtype="SOP")
    rows = [(a, "1. 목적 시험 계획"), (a, "4. 판정 기준 표"), (b, "1. 목적 변경 절차")]
    chunks = tuple(CorpusChunk(d, i, 1, 1, None, f"원문 {t}", t) for i, (d, t) in enumerate(rows))
    return Corpus("structure", "structure-v1-800", "tag", chunks, np.eye(3, dtype=np.float32))


def encoder(query):
    v = np.array([.2, .3, .9], dtype=np.float32)
    return v / np.linalg.norm(v)


def test_enriched_text_is_header_plus_unchanged_index_text_and_snippet_stays_source():
    corpus = make_corpus()
    texts = enriched_texts(corpus)
    assert all(t.endswith("\n" + c.index_text) for t, c in zip(texts, corpus.chunks))
    hits = Retriever(corpus, encoder, bm25_texts=texts).search("VP-0412 판정 기준", "hybrid_doc", UNRESTRICTED)
    assert hits[0].doc_key == "DOC-00A"
    assert hits[0].snippet.startswith("원문 ")  # source text, never the header
    assert "[문서정보]" not in "".join(h.snippet for h in hits)


def test_header_lets_bm25_reach_chunks_without_the_identifier():
    corpus = make_corpus()
    plain = Retriever(corpus, encoder).bm25.search(["vp-0412"], 10, np.ones(3, bool))
    enriched = Retriever(corpus, encoder, bm25_texts=enriched_texts(corpus)).bm25.search(["vp-0412"], 10, np.ones(3, bool))
    assert plain == [] and {p for p, _ in enriched} == {0, 1}


@pytest.mark.parametrize("mode", ["bm25", "dense", "hybrid", "hybrid_doc"])
def test_default_retriever_is_unchanged_stored_index_text_and_vectors(mode):
    """Regression: without E4 arguments the retriever uses stored index_text and stored embeddings."""
    corpus = make_corpus()
    default = Retriever(corpus, encoder)
    explicit = Retriever(corpus, encoder, bm25_texts=[c.index_text for c in corpus.chunks], vectors=corpus.vectors)
    assert default.vectors is corpus.vectors
    for query in ("VP-0412 판정 기준", "변경 절차", "시험 계획"):
        assert default.search(query, mode, UNRESTRICTED) == explicit.search(query, mode, UNRESTRICTED)
    assert default.bm25.search(["vp-0412"], 10, np.ones(3, bool)) == []  # header tokens never leak into default


def test_default_search_path_does_not_import_e4():
    import ast
    from pathlib import Path
    step2 = Path(__file__).resolve().parents[1] / "rag_step2"
    for path in step2.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        modules |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not any(m.startswith("rag_e4") for m in modules), path.name


def test_misaligned_search_representation_is_rejected():
    corpus = make_corpus()
    with pytest.raises(ValueError):
        Retriever(corpus, encoder, bm25_texts=["only one"])
    with pytest.raises(ValueError):
        Retriever(corpus, encoder, vectors=np.eye(2, dtype=np.float32))


def queries():
    return [GoldQuery("G1", "VP-0412 판정 기준", frozenset({"DOC-00A"}), query_type="identifier_exact",
                      metadata_filters=(("change_id", "CHG-2507"),)),
            GoldQuery("G2", "변경 절차", frozenset({"DOC-00B", "x1", "x2", "x3", "x4", "x5"}))]


def test_run_e4_arms_changes_ceiling_and_subsets():
    corpus = make_corpus()
    texts = enriched_texts(corpus)
    retrievers, build = build_retrievers(corpus, encoder, texts, corpus.vectors.copy())
    assert set(retrievers) == set(ARMS) == set(build)
    report = run_e4(retrievers, queries())
    assert set(report["conditions"]) == set(ARMS)
    assert report["fixed_conditions"] == {"corpus": "structure", "mode": "hybrid_doc", "depth": 50, "rrf_k": 60,
                                          "scope": "on", "top_k": 5, "header_version": "meta-header-v1"}
    assert report["recall_ceiling"]["queries_over_top_k"] == {"G2": round(5 / 6, 4)}
    assert report["subsets"]["identifier_queries"]["query_ids"] == ["G1"]
    assert set(report["changes_vs_baseline"]) == {"e4a", "e4b"}


def test_holdout_rejected_before_search():
    def must_not_encode(query):
        pytest.fail("holdout query reached the retriever")
    corpus = make_corpus()
    retrievers, _ = build_retrievers(corpus, must_not_encode, enriched_texts(corpus), corpus.vectors.copy())
    with pytest.raises(ValueError, match="holdout"):
        run_e4(retrievers, [GoldQuery("H", "x", frozenset({"DOC-00A"}), split="holdout")])
