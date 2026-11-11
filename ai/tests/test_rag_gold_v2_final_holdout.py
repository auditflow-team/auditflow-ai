"""E18 final Holdout18 re-validation helpers: arm map, holdout parsing, label fingerprint, config (no DB/model/GPU)."""

import json

import pytest

from rag_gold_v2 import final_holdout as f


def _rows(n=18):
    return [{"query_id": f"G{31 + i:03d}", "query": f"q{i}", "query_type": "document_by_id", "relevant_doc_ids": "DOC-001",
             "hard_negative_doc_ids": "DOC-002 | DOC-003", "metadata_filters": '{"lot_id": "L-2507"}', "eval_status": "include"}
            for i in range(n)]


def test_arm_map_matches_e16():
    assert f.ARMS["B0"] == ("bge", "B0", False) and f.ARMS["B1"] == ("bge", "B3", False)
    assert f.ARMS["B2"] == ("bge", "B0", True) and f.ARMS["B3"] == ("bge", "B3", True) and f.ARMS["B4"] == ("qwen", "B3", False)
    assert f.E16_KEY == {"B0": ("A", "base"), "B1": ("C", "base"), "B2": ("B", "cerrf"), "B3": ("C", "cerrf"),
                         "B4": ("E", "base")}


def test_parse_holdout_as_written():
    out = f.parse_holdout(_rows())
    assert len(out) == 18 and out[0]["relevant"] == ["DOC-001"] and out[0]["filters"] == (("lot_id", "L-2507"),)
    with pytest.raises(ValueError):
        f.parse_holdout(_rows(17))
    bad = _rows(); bad[3]["hard_negative_doc_ids"] = "DOC-001"
    with pytest.raises(ValueError):
        f.parse_holdout(bad)


def test_label_fingerprint_is_order_independent_and_label_sensitive():
    a = f.parse_holdout(_rows())
    assert f.label_fingerprint(a) == f.label_fingerprint(a[::-1])
    b = _rows(); b[0]["relevant_doc_ids"] = "DOC-009"
    assert f.label_fingerprint(a) != f.label_fingerprint(f.parse_holdout(b))


def test_frozen_config():
    cfg = f.frozen_config()
    assert json.dumps(cfg, sort_keys=True) == json.dumps(f.frozen_config(), sort_keys=True)
    assert "not blind" in cfg["status"] and cfg["gpu_policy"]["cpu_fallback"] is False
    assert cfg["order"][1].startswith("Dev30") and cfg["order"][2] == "read Holdout18 once"
    assert cfg["fixed"]["ce"]["max_length"] == 512 and cfg["fixed"]["ce"]["dtype"] == "float32"
    assert all(f.code_hashes()[k] == v for k, v in f.PINNED.items())
