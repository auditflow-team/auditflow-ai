"""E17 exploratory F0/F1 analysis helpers: warnings, distribution, membership, frozen config (no DB/model/GPU)."""

import json

from rag_gold_v2 import f01 as f


def _meta():
    b = {"approval": "승인", "product": "P-01", "lot": "L-2507", "change": "CHG-2507"}
    return {"R": {**b, "number": "SOP-1", "version": "v3.1", "type": "SOP"},
            "V": {**b, "number": "SOP-1", "version": "v4.0", "type": "SOP"},
            "X": {**b, "number": "VR-1", "version": "v1.0", "type": "Validation"},
            "L": {**b, "number": "VR-2", "version": "v1.0", "type": "Validation", "lot": "L-2508", "change": "CHG-2508"},
            "Y": {**b, "number": "VR-3", "version": "v1.0", "type": "Validation"}}


def test_warnings_other_version_and_missing():
    w = f.warnings_for(["V", "X", "Y", "L", "R"], ["R"], _meta())
    types = {x["type"] for x in w}
    assert "OTHER_VERSION_IN_TOP5" in types and "RECORD_ABOVE_REQUESTED_SOP" in types
    assert not any(x["type"] == "RELEVANT_MISSING_TOP5" for x in w)
    w2 = f.warnings_for(["V", "X", "Y", "L", "M", "R"], ["R"], {**_meta(), "M": _meta()["X"]})
    assert {"type": "RELEVANT_MISSING_TOP5", "doc": "R", "rank": 6} in w2


def test_warnings_other_lot_above_record():
    w = f.warnings_for(["L", "X"], ["X"], _meta())
    assert any(x["type"] == "OTHER_LOT_ABOVE_RELEVANT" and x["doc"] == "L" for x in w)
    assert f.warnings_for(["X", "L"], ["X"], _meta()) == []


def test_distribution_and_membership():
    d = f.distribution([1.0, 2.0, 3.0])
    assert d["n"] == 3 and d["mean"] == 2.0 and d["max_z"] > 1.2
    assert f.distribution([]) == {"n": 0} and f.distribution([5.0, 5.0])["max_z"] is None
    il = {"bm25": {"A", "B"}, "dense": {"B", "C"}}
    assert [f.membership(x, il) for x in "ABCD"] == ["bm25_only", "both", "dense_only", "neither"]


def test_frozen_config_and_arms():
    cfg = f.frozen_config()
    assert json.dumps(cfg, sort_keys=True) == json.dumps(f.frozen_config(), sort_keys=True)
    assert f.ARMS["F1"] == ("qwen", "B3") and f.ARMS["F0"] == ("bge", "B0") and f.CE5_ARM["F1"] == "E"
    assert "exploratory" in cfg["status"] and cfg["gpu_policy"]["cpu_fallback"] is False
    assert "Holdout18" in cfg["not_used"] and "parameter search" in cfg["not_used"]
