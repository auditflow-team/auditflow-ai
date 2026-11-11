"""Experiment C (E15): pinned settings, fingerprints, vector/meta checks, preflight decisions (no DB/model/GPU)."""

import json

import numpy as np

from rag_gold_v2 import exp_c as c
from rag_gold_v2 import fusion as f


def test_pinned_model_and_prompts():
    assert c.QWEN_REVISION == "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3" and len(c.QWEN_REVISION) == 40
    assert c.QWEN_SAFETENSORS_SHA256 == "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd"
    assert c.QWEN_QUERY_PROMPT == "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"
    assert c.QWEN_DOCUMENT_PROMPT == "" and c.QWEN_POOLING == "lasttoken" and c.MAX_TOKENS == 8192
    assert {a: v["dtype"] for a, v in c.ARMS.items()} == {"C0": "float32", "C1": "float32", "C1h": "float16"}
    assert c.MODES == ("hybrid_doc", "dense") and c.DIMENSION == 1024


def test_frozen_config_is_deterministic_and_scoped():
    cfg = c.frozen_config()
    assert json.dumps(cfg, sort_keys=True) == json.dumps(c.frozen_config(), sort_keys=True)
    assert cfg["fixed"]["rrf_k"] == 60 and cfg["fixed"]["depth"] == 50
    assert "Holdout18" in cfg["not_used"] and "custom instruction" in cfg["not_used"]
    assert "not an independent holdout" in cfg["sets"]
    assert cfg["higher_is_better"]["hn_all@5"] is False and cfg["higher_is_better"]["mrr@5"] is True


def test_input_fingerprint_is_order_and_text_sensitive():
    rows = [("DOC-001", 0, "가"), ("DOC-001", 1, "나")]
    a = c.input_fingerprint(rows)
    assert a == c.input_fingerprint(list(rows))
    assert a != c.input_fingerprint(rows[::-1])
    assert a != c.input_fingerprint([("DOC-001", 0, "가"), ("DOC-001", 1, "다")])


def _unit(n, d=c.DIMENSION, seed=0):
    v = np.random.default_rng(seed).normal(size=(n, d)).astype(np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def test_vector_problems():
    v = _unit(5)
    assert c.vector_problems(v, 5) == []
    assert c.vector_problems(v, 6)                           # shape
    w = v.copy(); w[0, 0] = np.nan
    assert any("non-finite" in x for x in c.vector_problems(w, 5))
    assert any("norm" in x for x in c.vector_problems(v * 2, 5))


def test_meta_round_trip_and_mismatch():
    v = _unit(4)
    meta = c.embedding_meta("C1", v, "fp", "dv")
    assert c.meta_problems(meta, "C1", v, "fp", "dv") == []
    assert c.meta_problems(meta, "C1", v, "other-fp", "dv")          # different corpus input
    assert c.meta_problems(meta, "C1h", v, "fp", "dv")               # different dtype arm
    v2 = v.copy(); v2[0, 0] += 1e-3
    assert any("vectors_sha256" in x for x in c.meta_problems(meta, "C1", v2, "fp", "dv"))


def test_probe_and_cosine():
    assert c.probe_positions(1393) == sorted(set(c.probe_positions(1393))) and len(c.probe_positions(1393)) == 8
    assert c.probe_positions(1393)[0] == 0 and c.probe_positions(1393)[-1] == 1392
    v = _unit(3)
    assert abs(c.min_row_cosine(v, v) - 1) < 1e-6 and c.min_row_cosine(v, -v) < -0.99


def test_preflight_decision():
    assert c.preflight_decision(True, 6.0, 7000, 3500) == []
    assert c.preflight_decision(False, 6.0, 7000, 3500)
    assert c.preflight_decision(True, 3.9, 7000, 3500)
    assert c.preflight_decision(True, 6.0, 3000, 3500)
    assert c.preflight_decision(None, None, None, 1)


def test_hn_comparisons_are_direction_aware():
    base = {"Q1": {"hn_all@5": 2}, "Q2": {"hn_all@5": 0}}
    other = {"Q1": {"hn_all@5": 1}, "Q2": {"hn_all@5": 1}}
    r = f.paired_compare(base, other, ["Q1", "Q2"], "hn_all@5")
    assert r["better"] == ["Q1"] and r["worse"] == ["Q2"]
