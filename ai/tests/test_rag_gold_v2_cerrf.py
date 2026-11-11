"""CE-RRF@10: CE ranking, third-voter fusion over the Top 10 only, ties, pre-registered settings (no model)."""

import json

import pytest

from rag_gold_v2.cerrf import (MAX_LENGTH, RERANKER_REVISION, RRF_K, SUCCESS, TOP_N, ce_ranks, cerrf_order,
                               frozen_config)


def test_pre_registered_settings():
    cfg = frozen_config("e" * 64)
    assert (TOP_N, RRF_K, MAX_LENGTH) == (10, 60, 512)
    assert RERANKER_REVISION == "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
    assert cfg["expected_sha256"] == "e" * 64 and cfg["fusion"]["rank_11_plus"] == "E0 order"
    assert SUCCESS["hn_max"] == {"on": {5: 11, 10: 19}, "off": {5: 18, 10: 29}}
    assert json.dumps(frozen_config("e" * 64), sort_keys=True) == json.dumps(cfg, sort_keys=True)


def test_ce_ranks_ties_by_e0_rank():
    assert ce_ranks(["A", "B", "C"], {"A": 0.5, "B": 0.9, "C": 0.5}) == {"B": 1, "A": 2, "C": 3}


def _rows(n=12):
    # (doc, e0_rrf, e0_rank, bm25_rank, dense_rank); strictly decreasing E0 RRF
    return [(f"D{i:02d}", 0.033 - i * 0.001, i, i, i) for i in range(1, n + 1)]


def test_only_top_n_reordered_and_rest_keep_e0_order():
    rows = _rows()
    cr = {r[0]: 11 - r[2] for r in rows[:TOP_N]}  # CE reverses the Top 10
    out = cerrf_order(rows, cr)
    assert sorted(out[:TOP_N]) == sorted(r[0] for r in rows[:TOP_N])
    assert out[TOP_N:] == [r[0] for r in rows[TOP_N:]]  # ranks 11+ unchanged


def test_third_vote_formula_and_tie_rule():
    rows = [("A", 0.0320, 1, 1, 3), ("B", 0.0318, 2, 2, 1)] + [(f"X{i}", 0.02 - i * 1e-4, i + 2, None, i) for i in range(1, 9)]
    cr = {"A": 2, "B": 1, **{f"X{i}": i + 2 for i in range(1, 9)}}
    out = cerrf_order(rows, cr)
    # A: 0.0320 + 1/62 = 0.048129 ; B: 0.0318 + 1/61 = 0.048193 -> B first
    assert out[:2] == ["B", "A"]
    tie = [("A", 0.03, 1, 2, 2), ("B", 0.03, 2, 1, 2)] + [(f"Y{i}", 0.01, i + 2, None, None) for i in range(8)]
    cr2 = {"A": 1, "B": 1, **{f"Y{i}": i + 3 for i in range(8)}}
    assert cerrf_order(tie, cr2)[:2] == ["A", "B"]  # equal score, equal best rank 1 -> E0 rank


def test_rows_beyond_top_n_cannot_enter_top_n():
    rows = _rows(15)
    cr = {r[0]: r[2] for r in rows[:TOP_N]}
    out = cerrf_order(rows, cr)
    assert set(out[:TOP_N]) == {r[0] for r in rows[:TOP_N]}
    with pytest.raises(KeyError):
        cerrf_order(rows, {})
