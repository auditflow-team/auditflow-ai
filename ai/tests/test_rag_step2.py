"""STEP 2 offline retrievers: tokenizer, rankers, scope, grouping, experiment guards (no DB, no model)."""

from math import log
from pathlib import Path
import uuid

import numpy as np
from openpyxl import Workbook
import pytest

from rag_step1.gold import GoldQuery, load_dev_gold
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef
from rag_step2.experiments import run_e1, run_e2
from rag_step2.ranking import Bm25Index, dense_search, rrf
from rag_step2.retriever import Retriever
from rag_step2.scope import UNRESTRICTED, Scope, scope_from_gold
from rag_step2.tokenizer import tokenize


# ---------- tokenizer ----------

def test_identifiers_are_kept_whole_lowercased_and_split_on_slash():
    tokens = tokenize("CHG-2507/P-01/L-2507 SOP-QA-021 v3.1 RM17-SPEC")
    for expected in ("chg-2507", "p-01", "l-2507", "sop-qa-021", "v3.1", "rm17-spec"):
        assert expected in tokens
    assert "2507" not in tokens and "chg" not in tokens  # never broken into pieces


def test_identifier_prefixes_and_attached_particles():
    tokens = tokenize("DEV-2507-03-CAPA는 VP-0412에서")
    assert {"dev-2507", "dev-2507-03", "dev-2507-03-capa", "vp-0412"} <= set(tokens)
    assert "vp-0412에서" not in tokens and "에서" in tokens and "는" in tokens


def test_hangul_bigrams_and_words():
    assert tokenize("안정성 시험") == ["안정", "정성", "시험"]
    assert tokenize("주 Test 2025") == ["주", "test", "2025"]


# ---------- rankers ----------

def test_bm25_matches_okapi_formula():
    docs = [["a", "b"], ["a", "a", "c"], ["c"]]
    index = Bm25Index(docs)
    avg = 2.0
    idf_a = log(1 + (3 - 2 + .5) / (2 + .5))
    expected = idf_a * 2 * 2.2 / (2 + 1.2 * (1 - .75 + .75 * 3 / avg))
    assert index.scores(["a", "a"])[1] == pytest.approx(expected)  # duplicate query term counts once
    allowed = np.array([True, False, True])
    assert [p for p, _ in index.search(["a"], 10, allowed)] == [0]  # masked and zero-score rows dropped


def test_dense_cosine_ranking_mask_and_validation():
    vectors = np.eye(3, dtype=np.float32)
    assert [p for p, _ in dense_search(vectors, [0, 1, 0], 2, np.ones(3, bool))] == [1, 0]
    assert [p for p, _ in dense_search(vectors, [0, 1, 0], 3, np.array([True, False, True]))] == [0, 2]
    with pytest.raises(ValueError):
        dense_search(vectors, [np.nan, 0, 0], 1, np.ones(3, bool))


def test_rrf_k60_values_and_deterministic_ties():
    fused = rrf([[(7, 9.0), (3, 8.0)], [(3, .9), (7, .8)]], k=60)
    assert fused == [(3, pytest.approx(1 / 62 + 1 / 61)), (7, pytest.approx(1 / 61 + 1 / 62))]
    assert [p for p, _ in fused] == [3, 7]  # equal scores -> lower position first


# ---------- scope ----------

def doc(key, product="P-01", lot="L-2507", change="CHG-2507"):
    return CorpusDocument(DocRef(uuid.uuid5(uuid.NAMESPACE_URL, key), "v1.0", key.lower() * 8), key,
                          f"title {key}", product, lot, change)


def test_scope_contract_null_rules():
    assert UNRESTRICTED.allows(doc("DOC-001", "P-02", "L-2508", "CHG-2508"))
    scope = Scope(change_number="CHG-2507")
    assert scope.allows(doc("DOC-001"))
    assert scope.allows(doc("DOC-002", change=None))  # document NULL (공통/해당 없음) passes
    assert not scope.allows(doc("DOC-003", change="CHG-2508"))


def test_gold_filter_mapping_reports_non_contract_keys():
    scope, excluded = scope_from_gold((("approval_status", "승인"), ("change_id", "CHG-2507"),
                                       ("document_role", "Validation Protocol")))
    assert scope == Scope(change_number="CHG-2507")
    assert excluded == ("approval_status", "document_role")
    assert scope_from_gold(None) == (UNRESTRICTED, ())
    assert scope_from_gold(()) == (UNRESTRICTED, ())


# ---------- retriever grouping ----------

def make_corpus():
    docs = [doc("DOC-001"), doc("DOC-002", change="CHG-2508"), doc("DOC-003", change=None)]
    texts = [(0, "CHG-2507 변경 승인 기록"), (0, "CHG-2507 변경 영향 평가"), (1, "CHG-2508 변경 승인"),
             (2, "공통 절차 변경")]
    chunks = tuple(CorpusChunk(docs[d], i, 1, 1, None, f"  원문 {t}\n", t) for i, (d, t) in enumerate(texts))
    vectors = np.eye(4, dtype=np.float32)
    return Corpus("structure", "structure-v1-800", "tag", chunks, vectors)


def encoder(query):
    return np.array([.9, .8, .1, .5], dtype=np.float32) / np.linalg.norm([.9, .8, .1, .5])


def test_document_level_rrf_keeps_split_evidence_together():
    a, b, c = doc("DOC-00A"), doc("DOC-00B"), doc("DOC-00C")
    rows = [(a, "alpha alpha"), (a, "zzz"), (b, "alpha beta"), (c, "gamma")]
    chunks = tuple(CorpusChunk(d, i, 1, 1, None, t, t) for i, (d, t) in enumerate(rows))
    corpus = Corpus("structure", "structure-v1-800", "tag", chunks, np.eye(4, dtype=np.float32))
    query = np.array([.1, .9, .5, .3], dtype=np.float32)
    retriever = Retriever(corpus, lambda q: query / np.linalg.norm(query))
    # BM25 best chunk of A is #0, dense best chunk of A is #1: chunk-level RRF lets B win.
    assert retriever.search("alpha", "hybrid", UNRESTRICTED)[0].doc_key == "DOC-00B"
    hits = retriever.search("alpha", "hybrid_doc", UNRESTRICTED)
    assert [h.doc_key for h in hits] == ["DOC-00A", "DOC-00B", "DOC-00C"]
    assert hits[0].relevance_score == pytest.approx(round(2 / 61, 6))
    assert hits[0].snippet == "alpha alpha"  # best-ranked chunk (rank 1 in BM25, tie -> lower position)


@pytest.mark.parametrize("mode", ["bm25", "dense", "hybrid", "hybrid_doc"])
def test_one_hit_per_document_version_with_contract_fields(mode):
    hits = Retriever(make_corpus(), encoder).search("CHG-2507 변경", mode, UNRESTRICTED, top_k=5, depth=10)
    assert [h.doc_key for h in hits][0] == "DOC-001"
    assert len({h.document for h in hits}) == len(hits)
    assert [h.rank for h in hits] == list(range(1, len(hits) + 1))
    assert hits[0].snippet == "원문 CHG-2507 변경 승인 기록"  # unmodified source text, whitespace-collapsed
    assert set(vars(hits[0])) == {"document", "doc_key", "title", "page", "snippet", "relevance_score", "rank"}


def test_scope_is_applied_before_ranking_and_limits_are_enforced():
    retriever = Retriever(make_corpus(), encoder)
    keys = [h.doc_key for h in retriever.search("CHG-2508 변경", "hybrid", Scope(change_number="CHG-2507"))]
    assert "DOC-002" not in keys and set(keys) <= {"DOC-001", "DOC-003"}
    for bad in ({"top_k": 0}, {"top_k": 6}, {"top_k": 5, "depth": 4}):
        with pytest.raises(ValueError):
            retriever.search("변경", "bm25", UNRESTRICTED, **bad)
    with pytest.raises(ValueError):
        retriever.search(" ", "bm25", UNRESTRICTED)
    with pytest.raises(ValueError):
        retriever.search("변경", "acl_off", UNRESTRICTED)


# ---------- experiments ----------

def dev_queries():
    return [GoldQuery("G1", "CHG-2507 변경 승인", frozenset({"DOC-001"}), query_type="identifier_exact",
                      metadata_filters=(("approval_status", "승인"), ("change_id", "CHG-2507"))),
            GoldQuery("G2", "CHG-2508 변경", frozenset({"DOC-002"}), metadata_filters=(("change_id", "CHG-2507"),))]


def test_reports_are_dev_only_no_acl_and_record_scope_exclusions():
    retriever = Retriever(make_corpus(), encoder)
    e1 = run_e1(retriever, dev_queries(), depths=(5, 10))
    assert e1["offline_no_acl"] is True and e1["holdout_used"] is False and e1["split"] == "dev"
    assert {(c["mode"], c["depth"], c["scope"]) for c in e1["conditions"]} == {
        (m, d, "off") for m in ("bm25", "dense", "hybrid", "hybrid_doc") for d in (5, 10)}
    e2 = run_e2(retriever, dev_queries(), depth=10)
    assert e2["gold_filter_keys_not_applied"] == {"approval_status": 1}
    on = next(c for c in e2["conditions"] if c["mode"] == "hybrid" and c["scope"] == "on")
    g2 = next(q for q in on["queries"] if q["query_id"] == "G2")
    assert g2["relevant_excluded_by_scope"] == ["DOC-002"] and "DOC-002" not in g2["returned"]
    assert next(q for q in on["queries"] if q["query_id"] == "G1")["gold_filter_keys_not_applied"] == ["approval_status"]


def test_holdout_queries_are_rejected_before_any_search():
    def must_not_encode(query):
        pytest.fail("holdout query reached the retriever")
    with pytest.raises(ValueError, match="holdout"):
        run_e1(Retriever(make_corpus(), must_not_encode),
               [GoldQuery("H1", "CHG-2507", frozenset({"DOC-001"}), split="holdout")], depths=(5,))


# ---------- Gold optional columns ----------

def test_optional_gold_columns_parsed_for_dev_only(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.title = "Gold Set"
    sheet.append(["query_id", "query", "query_type", "relevant_doc_ids", "metadata_filters", "split"])
    sheet.append(["d1", "q", "identifier_exact", "DOC-001", '{"lot_id": "L-2507", "change_id": "CHG-2507"}', "dev"])
    sheet.append(["d2", "q2", None, "DOC-002", "{}", "dev"])
    sheet.append(["h1", "SECRET", "x", "not parsed", "{not json", "holdout"])  # malformed but never parsed
    path = tmp_path / "gold.xlsx"
    book.save(path)
    gold = load_dev_gold(path, {"dev": 2, "holdout": 1})
    assert gold.queries[0].metadata_filters == (("change_id", "CHG-2507"), ("lot_id", "L-2507"))
    assert gold.queries[0].query_type == "identifier_exact"
    assert gold.queries[1].metadata_filters == ()
    assert "SECRET" not in repr(gold)


def test_real_gold_dev_filters_loaded_without_holdout():
    path = next((Path(__file__).resolve().parents[2] / "backend/dummy_data").glob("*.xlsx"))
    gold = load_dev_gold(path)
    assert len(gold.queries) == 30 and all(q.split == "dev" for q in gold.queries)
    assert all(q.metadata_filters is not None and q.query_type for q in gold.queries)
