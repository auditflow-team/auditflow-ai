"""Gold v2 E0 evaluation helpers and the committed Dev30 reference (no DB, no model)."""

import copy
import json
import re
import statistics

import pytest

from openpyxl import Workbook

from rag_gold_v2.__main__ import (KS, LABEL_REVIEW_PENDING, REFERENCE_METRICS, REFERENCE_PATH, SCOPES, build_reference,
                                  compare_to_reference, dev_hard_negatives, failure, frozen_config, query_metrics)

RANKED = ["X", "A", "H", "Y", "Z", "W", "B", "V", "U", "T", "S"]


# ---------- per-query metrics (shared E0 computation) ----------

def test_query_metrics_hit_recall_mrr_at_5_and_10():
    m = query_metrics(RANKED, {"A", "B"}, {"H", "S"}, {"H"}, bm25=["A"], dense=["B"])
    assert (m["hit@5"], m["recall@5"], m["mrr@5"]) == (1, 0.5, 0.5)
    assert (m["hit@10"], m["recall@10"], m["mrr@10"]) == (1, 1.0, 0.5)
    assert m["relevant_fused_ranks"] == {"A": 2, "B": 7}
    assert (m["hn_all@5"], m["hn_scope@5"], m["hn_all@10"]) == (1, 1, 1)  # S is rank 11
    assert m["candidate_recall"] == 1.0
    assert [(f["doc"], f["k"]) for f in m["failures"]] == [("B", 5)]


def test_query_metrics_miss_and_missing_document():
    m = query_metrics(["X", "Y"], {"A"}, set(), set(), bm25=[], dense=[])
    assert (m["hit@5"], m["recall@10"], m["mrr@10"]) == (0, 0.0, 0.0)
    assert m["relevant_fused_ranks"] == {"A": None}
    assert {f["category"] for f in m["failures"]} == {"NOT_IN_CANDIDATES"}


def test_query_metrics_rejects_duplicate_documents():
    with pytest.raises(ValueError):
        query_metrics(["A", "A"], {"A"}, set(), set(), [], [])


@pytest.mark.parametrize("bm25,dense,category", [
    ([], [], "NOT_IN_CANDIDATES"), (["B"], [], "BM25_ONLY"), ([], ["B"], "DENSE_ONLY"),
    (["B"], ["B"], "BOTH_LISTS_RANKED_LOW")])
def test_failure_categories(bm25, dense, category):
    f = failure("B", 5, RANKED, bm25, dense, {"A", "B"}, {"H"})
    assert f["category"] == category and f["fused_rank"] == 7
    assert [a["tag"] for a in f["above_top10"][:3]] == ["UNLABELED", "RELEVANT", "HN"]


# ---------- dev-only hard negatives ----------

def test_dev_hard_negatives_reads_dev_rows_only(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet.title = "Gold Set"
    sheet.append(["query_id", "query", "relevant_doc_ids", "hard_negative_doc_ids", "split"])
    sheet.append(["d1", "q", "DOC-001", "DOC-003 | DOC-002", "dev"])
    sheet.append(["d2", "q", "DOC-001", None, "dev"])
    sheet.append(["h1", "SECRET", "DOC-009", "{not | parsed", "holdout"])
    sheet.append([None, None, None, None, None])
    path = tmp_path / "gold.xlsx"
    book.save(path)
    assert dev_hard_negatives(path) == {"d1": ["DOC-002", "DOC-003"], "d2": []}


def test_runner_does_not_import_modules_missing_from_main():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "rag_gold_v2" / "__main__.py").read_text(encoding="utf-8")
    for module in ("rag_fusion", "rag_x3", "rag_x4", "rag_x8b", "rag_x8c", "rag_e3", "rag_e4", "rag_gold_v2.e1"):
        assert f"from {module}" not in source and f"import {module}" not in source, module


# ---------- frozen config ----------

def test_frozen_config_is_deterministic_and_matches_the_reference_hash_inputs():
    a, b = frozen_config(), frozen_config()
    assert a == b and json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert a["ranking"]["mode"] == "hybrid_doc" and a["ranking"]["depth_chunks"] == 50 and a["ranking"]["rrf_k"] == 60
    assert a["excluded_queries"] == [] and a["label_review_pending"] == list(LABEL_REVIEW_PENDING)
    assert a["corpus"]["reindex"] is False


# ---------- reference build / compare ----------

def _report(n=30):
    def row(top):
        m = query_metrics(top, {"DOC-001"}, {"DOC-002"}, {"DOC-002"}, [], [])
        m["top10"] = [{"doc": d, "tag": "", "title": "제목"} for d in top[:10]]
        return m
    per_query = {f"G{i:03d}": {"query": "질문", "label_review_pending": f"G{i:03d}" in LABEL_REVIEW_PENDING,
                               "off": row(["DOC-001", "DOC-002"]), "on": row(["DOC-002", "DOC-001"])}
                 for i in range(1, n + 1)}
    summary = {s: {k: 0.0 for k in ("hit@5", "recall@5", "mrr@5", "ndcg@5", "hit@10", "recall@10", "mrr@10",
                                    "ndcg@10", "candidate_recall")} |
               {f"{h}@{k}_total": 0 for h in ("hn_all", "hn_scope") for k in KS} for s in SCOPES}
    summary["hn_denominators"] = {"hn_all": 30, "hn_scope_pass": 30}
    return {"split": "dev", "holdout_used": False, "config_sha256": "c" * 64, "gold_sha256": "g" * 64,
            "stored_model_tag": "tag", "corpus_chunks": 1, "corpus_documents": 1, "generated_at": "2026-11-09T00:00:00",
            "device": "cuda", "running_tag_equals_stored": True, "compat": {"min_cosine": 1.0},
            "encoder_spec": {"torch_version": "t", "transformers_version": "tr", "sentence_transformers_version": "st"},
            "summary": summary, "per_query": per_query}


def test_build_reference_drops_query_text_titles_and_keeps_top10_and_metrics():
    ref = build_reference(_report())
    text = json.dumps(ref, ensure_ascii=False)
    assert "질문" not in text and "제목" not in text
    assert ref["per_query"]["G001"]["on"]["top10"] == ["DOC-002", "DOC-001"]
    assert set(REFERENCE_METRICS) <= set(ref["per_query"]["G001"]["off"])
    assert compare_to_reference(_report(), ref) == []


def test_build_reference_refuses_non_dev_or_holdout_reports():
    for bad in ({"split": "holdout"}, {"holdout_used": True}):
        with pytest.raises(ValueError):
            build_reference(_report() | bad)
    with pytest.raises(ValueError):
        build_reference(_report(29))


def test_compare_to_reference_detects_rank_metric_and_identity_changes():
    ref = build_reference(_report())
    changed = _report()
    changed["per_query"]["G002"]["on"]["top10"].reverse()
    changed["per_query"]["G003"]["off"]["mrr@5"] = 0.5
    changed["stored_model_tag"] = "other"
    diffs = compare_to_reference(changed, ref)
    assert any(d.startswith("G002/on top10") for d in diffs)
    assert any(d.startswith("G003/off mrr@5") for d in diffs)
    assert any(d.startswith("corpus.model_tag") for d in diffs)
    missing = copy.deepcopy(_report())
    del missing["per_query"]["G030"]
    assert compare_to_reference(missing, ref)[-1] == "query ids differ"


# ---------- committed reference (Gold v2 Dev30 E0) ----------

def test_committed_reference_is_dev_only_and_has_no_text_or_local_values():
    raw = REFERENCE_PATH.read_text(encoding="utf-8")
    ref = json.loads(raw)
    assert ref["split"] == "dev" and ref["holdout_used"] is False and ref["queries"] == 30
    assert sorted(ref["per_query"]) == [f"G{i:03d}" for i in range(1, 31)]
    assert not re.search(r"[가-힣]", raw)  # no query text / titles
    assert not re.search(r"[A-Za-z]:\\\\|/Users/|AppData|postgresql|localhost|127\.0\.0\.1", raw)
    assert ref["config_sha256"] == "fb94c546f64ea07c71b67ccaa0489e93614af14aac2ab4580cf7a30717a8f7de"
    assert ref["corpus"]["model_tag"].endswith(":a294c9f1611c0820")


def test_committed_reference_summary_equals_mean_of_per_query_metrics():
    ref = json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))
    for s in SCOPES:
        for m in ("hit@5", "recall@5", "mrr@5", "hit@10", "recall@10", "mrr@10"):
            mean = statistics.fmean(q[s][m] for q in ref["per_query"].values())
            assert round(mean, 4) == ref["summary"][s][m], (s, m)
        for h in ("hn_all", "hn_scope"):
            for k in KS:
                assert sum(q[s][f"{h}@{k}"] for q in ref["per_query"].values()) == ref["summary"][s][f"{h}@{k}_total"]
        for q in ref["per_query"].values():
            assert len(q[s]["top10"]) == len(set(q[s]["top10"])) == 10
