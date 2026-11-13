"""E16 CE five-arm experiment: CE-RRF rule generalisation, pure CE, CE input recall, pinned config (no DB/model/GPU)."""

import json

from rag_gold_v2 import ce5 as c
from rag_gold_v2 import cerrf as cr


def test_rrf_from_ranks_matches_document_rrf_summation():
    assert c.rrf_from_ranks(1, 3) == 0.0 + 1 / 61 + 1 / 63
    assert c.rrf_from_ranks(None, 2) == 1 / 62 and c.rrf_from_ranks(None, None) == 0.0


def _setup():
    base = [f"D{i}" for i in range(1, 13)]
    list_rank = {"bm25": {d: i + 1 for i, d in enumerate(base)}, "dense": {d: 12 - i for i, d in enumerate(base)}}
    scores = {d: float(i) for i, d in enumerate(base[:10])}            # CE prefers the base's rank 10
    return base, list_rank, scores


def test_cerrf_rows_reproduce_cerrf_order_inputs():
    base, list_rank, scores = _setup()
    rows = c.cerrf_rows(base, list_rank)
    assert rows[0] == ("D1", 1 / 61 + 1 / 72, 1, 1, 12)
    ranks = cr.ce_ranks(base[:10], scores)
    out = cr.cerrf_order(rows, ranks)
    assert out[10:] == base[10:] and sorted(out[:10]) == sorted(base[:10])   # ranks 11+ keep base order


def test_dbsf_only_selects_candidates():
    """Same Top10 set from two different base orders -> identical CE-RRF Top10 when list ranks are equal."""
    base, list_rank, scores = _setup()
    other = base[:10][::-1] + base[10:]                                     # DBSF-like different order, same set
    r1 = cr.cerrf_order(c.cerrf_rows(base, list_rank), cr.ce_ranks(base[:10], scores))
    r2 = cr.cerrf_order(c.cerrf_rows(other, list_rank), cr.ce_ranks(other[:10], scores))
    assert set(r1[:10]) == set(r2[:10])
    # final keys depend on BM25/Dense/CE ranks, not on the base (DBSF) score; base rank only breaks exact ties
    assert r1[:10] == r2[:10]


def test_pure_ce_and_input_recall():
    base, _, scores = _setup()
    ranks = cr.ce_ranks(base[:10], scores)
    pure = c.pure_ce_order(base, ranks)
    assert pure[:10] == base[:10][::-1] and pure[10:] == base[10:]
    assert c.ce_input_recall(base, ["D3", "D11"]) == 0.5 and c.ce_input_recall(base, ["D10"]) == 1.0


def test_frozen_config():
    cfg = c.frozen_config()
    assert json.dumps(cfg, sort_keys=True) == json.dumps(c.frozen_config(), sort_keys=True)
    assert cfg["ce"]["device"] == "cuda" and cfg["ce"]["dtype"] == "float32" and cfg["ce"]["max_length"] == 512
    assert cfg["gpu_policy"]["cpu_fallback"] is False and cfg["arms"]["C"]["candidate_fusion"] == "dbsf"
    assert "selects the CE input Top10" in cfg["dbsf_role"] and "Holdout18" in cfg["not_used"]
    assert "not production response times" in cfg["latency"]
    assert all(c.code_hashes()[f] == h for f, h in c.PINNED_CODE.items())
