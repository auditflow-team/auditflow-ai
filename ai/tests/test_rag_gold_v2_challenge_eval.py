"""E14 Challenge B0 vs B3: label loading, gating constants, confusion classification (no DB/model)."""

import csv
import hashlib
import json

import pytest

from rag_gold_v2 import challenge_eval as c
from rag_gold_v2 import fusion as f

COLS = ["candidate_id", "review_status", "reviewer", "query", "challenge_type", "query_type", "relevant_doc_ids",
        "hard_negative_doc_ids", "metadata_filters_draft", "hard_negative_reasons"]


def _write(tmp_path, rows):
    p = tmp_path / "c.csv"
    with p.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS); w.writeheader(); w.writerows(rows)
    return p


def _rows():
    rows = [{"candidate_id": f"CH-{i:02d}", "review_status": "APPROVED", "reviewer": "bblue6", "query": f"q{i}",
             "challenge_type": "t", "query_type": "document_by_id", "relevant_doc_ids": "DOC-001",
             "hard_negative_doc_ids": "DOC-002 | DOC-003", "metadata_filters_draft": "{}", "hard_negative_reasons": ""}
            for i in range(1, 14)]
    rows[2].update(relevant_doc_ids="DOC-071", hard_negative_doc_ids="DOC-080 | DOC-086 | DOC-074",
                   metadata_filters_draft='{"lot_id": "L-2507"}')
    return rows


def test_load_challenge_accepts_approved_and_parses_labels(tmp_path):
    out = c.load_challenge(_write(tmp_path, _rows()))
    assert len(out) == 13 and out[2]["relevant"] == ["DOC-071"] and out[2]["filters"] == (("lot_id", "L-2507"),)
    assert out[0]["hard_negatives"] == ["DOC-002", "DOC-003"]


@pytest.mark.parametrize("change", [{"review_status": "PENDING"}, {"reviewer": "someone"},
                                    {"hard_negative_doc_ids": "DOC-001"}, {"relevant_doc_ids": ""}])
def test_load_challenge_rejects_unapproved_or_bad_labels(tmp_path, change):
    rows = _rows(); rows[5].update(change)
    with pytest.raises(ValueError):
        c.load_challenge(_write(tmp_path, rows))


def test_ch03_must_be_doc071_only(tmp_path):
    rows = _rows(); rows[2]["relevant_doc_ids"] = "DOC-071 | DOC-072"
    with pytest.raises(ValueError):
        c.load_challenge(_write(tmp_path, rows))
    rows = _rows(); rows[2]["hard_negative_doc_ids"] = "DOC-072"
    with pytest.raises(ValueError):
        c.load_challenge(_write(tmp_path, rows))
    with pytest.raises(ValueError):
        c.load_challenge(_write(tmp_path, _rows()[:12]))


def test_pinned_experiment_b_and_parameters():
    assert c.FUSION_SHA256 == hashlib.sha256((c.ROOT / "ai/rag_gold_v2/fusion.py").read_bytes()).hexdigest()
    assert c.ARMS == ("B0", "B3") and f.ARM_SPEC["B3"] == ("dbsf", "candidates", "real_score")
    assert f.WEIGHT_DENSE == 0.5 and c.DEPTH == 50
    cfg = c.frozen_config()
    assert json.dumps(cfg, sort_keys=True) == json.dumps(c.frozen_config(), sort_keys=True)
    assert "not an independent holdout" in cfg["set_status"] and "Holdout18" in cfg["not_used"]


def _meta():
    base = {"approval": "승인", "product": "P-01", "lot": "L-2507", "change": "CHG-2507"}
    return {"R": {**base, "number": "VR-1", "version": "v1.0", "type": "Validation"},
            "L": {**base, "number": "VR-2", "version": "v1.0", "type": "Validation", "lot": "L-2508", "change": "CHG-2508"},
            "V": {**base, "number": "SOP-1", "version": "v3.1", "type": "SOP"},
            "S": {**base, "number": "SOP-1", "version": "v4.0", "type": "SOP"},
            "D": {**base, "number": "VR-1-D", "version": "v1.0", "type": "Validation", "approval": "초안"}}


def test_classify_confusions():
    m = _meta()
    assert "Lot·변경·제품" in c.classify("L", ["R"], m)
    assert c.classify("V", ["S"], m) == ["버전"]
    assert "공통 SOP" in c.classify("S", ["R"], m)
    assert "개별 기록(SOP 요청)" in c.classify("R", ["S"], m)
    assert "상태:초안" in c.classify("D", ["R"], m)


def test_above_first_relevant():
    assert c.above_first_relevant(["A", "B", "R", "C"], ["R"]) == ["A", "B"]
    assert c.above_first_relevant(["A", "B", "C", "D", "E", "R"], ["R"]) == ["A", "B", "C", "D", "E"]
    assert c.above_first_relevant(["R", "A"], ["R"]) == []
