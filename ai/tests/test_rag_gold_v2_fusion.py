"""E13 fusion B0-B4: normalization formulas vs AutoRAG source, boundaries, absent/imputed scores, ties, gates,
HN direction, power record (no DB, no model, no torch)."""

import json

import numpy as np
import pytest

from rag_gold_v2 import fusion as f


# --- AutoRAG legacy hybrid_cc formulas, transcribed verbatim (legacy/autorag/nodes/hybridretrieval/hybrid_cc.py) ---
def autorag_mm(a):
    a = np.array(a); return (a - a.min()) / (a.max() - a.min())


def autorag_tmm(a, fixed_min):
    a = np.array(a); return (a - fixed_min) / (a.max() - fixed_min)


def autorag_dbsf(a):
    a = np.array(a); lo, hi = a.mean() - 3 * a.std(), a.mean() + 3 * a.std(); return (a - lo) / (hi - lo)


def autorag_fuse(sem_ids, lex_ids, sem_scores, lex_scores, norm, weight, sem_min=-1.0, lex_min=0.0):
    """fuse_per_query: normalize each list, outer-join by id, fillna(0), weight*semantic + (1-weight)*lexical."""
    ns = norm(sem_scores, sem_min) if norm is autorag_tmm else norm(sem_scores)
    nl = norm(lex_scores, lex_min) if norm is autorag_tmm else norm(lex_scores)
    s, l = dict(zip(sem_ids, ns)), dict(zip(lex_ids, nl))
    return {d: weight * s.get(d, 0.0) + (1 - weight) * l.get(d, 0.0) for d in set(s) | set(l)}


def test_normalize_matches_autorag_on_regular_inputs():
    x = [3.2, -0.4, 1.0, 7.5, 0.0]
    assert np.allclose(f.normalize("mm", x), autorag_mm(x))
    assert np.allclose(f.normalize("tmm", x, theta=-1.0), autorag_tmm(x, -1.0))
    assert np.allclose(f.normalize("dbsf", x), autorag_dbsf(x))


def test_normalize_boundaries_and_degenerate_denominators():
    assert f.normalize("mm", []).size == 0
    assert list(f.normalize("mm", [0.7])) == [0.0]                    # single value: max == min -> zeros
    assert list(f.normalize("mm", [2.0, 2.0])) == [0.0, 0.0]
    assert list(f.normalize("dbsf", [5.0, 5.0, 5.0])) == [0.0, 0.0, 0.0]  # sd == 0 -> zeros (AutoRAG: NaN)
    assert list(f.normalize("tmm", [0.0, 0.0], theta=0.0)) == [0.0, 0.0]  # BM25 all zero: max == theta -> zeros
    mm = f.normalize("mm", [-0.2, 0.3, 0.8])                           # negative cosine is a valid low end
    assert mm[0] == 0.0 and mm[-1] == 1.0
    t = f.normalize("tmm", [0.2, 0.5, 0.8], theta=-1.0)
    assert np.allclose(t, [(0.2 + 1) / 1.8, (0.5 + 1) / 1.8, 1.0])     # theta=-1 compresses the dense range
    d = f.normalize("dbsf", [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 100.0])
    assert d.max() > 0.9 and d.min() >= 0.0                            # no clipping; formula as AutoRAG
    with pytest.raises(ValueError):
        f.normalize("z", [1, 2])


def _toy():
    cands = ["A", "B", "C", "D"]
    raw = {"bm25": {"A": 9.0, "B": 4.0, "C": 0.0, "D": 1.0},          # C: no BM25 match (imputed 0)
           "dense": {"A": 0.30, "B": 0.62, "C": 0.70, "D": 0.35}}      # D: dense absent from list (imputed 0.35)
    in_list = {"bm25": {"A", "B", "D"}, "dense": {"A", "B", "C"}}
    return cands, raw, in_list


def test_b1_equals_autorag_fuse_per_query():
    cands, raw, in_list = _toy()
    sem_ids = sorted(in_list["dense"]); lex_ids = sorted(in_list["bm25"])
    want = autorag_fuse(sem_ids, lex_ids, [raw["dense"][d] for d in sem_ids], [raw["bm25"][d] for d in lex_ids],
                        lambda a: autorag_mm(a), 0.5)
    got = f.arm_scores("B1", cands, raw, in_list)
    assert set(want) == set(got) and all(abs(got[d]["fused"] - want[d]) < 1e-12 for d in want)


def test_b2_equals_autorag_v0211_union_then_mm():
    """v0.2.11: each list is extended with the other list's ids and their real scores, then hybrid_cc runs."""
    cands, raw, in_list = _toy()
    want = autorag_fuse(cands, cands, [raw["dense"][d] for d in cands], [raw["bm25"][d] for d in cands],
                        lambda a: autorag_mm(a), 0.5)
    got = f.arm_scores("B2", cands, raw, in_list)
    assert all(abs(got[d]["fused"] - want[d]) < 1e-12 for d in cands)


def test_b3_b4_equal_autorag_on_union():
    cands, raw, in_list = _toy()
    for arm, norm in (("B3", autorag_dbsf), ("B4", autorag_tmm)):
        if norm is autorag_tmm:
            nd = autorag_tmm([raw["dense"][d] for d in cands], -1.0); nb = autorag_tmm([raw["bm25"][d] for d in cands], 0.0)
        else:
            nd = norm([raw["dense"][d] for d in cands]); nb = norm([raw["bm25"][d] for d in cands])
        got = f.arm_scores(arm, cands, raw, in_list)
        for i, d in enumerate(cands):
            assert abs(got[d]["fused"] - (0.5 * nd[i] + 0.5 * nb[i])) < 1e-12


def test_b2a_isolates_range_and_b2_isolates_imputation():
    cands, raw, in_list = _toy()
    b1, b2a, b2 = (f.arm_scores(a, cands, raw, in_list) for a in ("B1", "B2a", "B2"))
    # B2a: absent documents still 0, like B1 ...
    assert b2a["C"]["n_bm25"] == 0.0 and b2a["D"]["n_dense"] == 0.0
    # ... but the range comes from all candidates (C's bm25 0 widens the BM25 range: B's n_bm25 changes)
    assert b2a["B"]["n_bm25"] != b1["B"]["n_bm25"]
    # B2 differs from B2a only for absent documents
    assert b2["D"]["n_dense"] > 0.0 and b2["C"]["n_bm25"] == 0.0     # C imputed 0 is also the range minimum
    for d in cands:
        for r in f.RETRIEVERS:
            if d in in_list[r]:
                assert b2[d][f"n_{r}"] == b2a[d][f"n_{r}"]


def test_zero_and_negative_scores_and_empty_list():
    cands = ["A", "B"]
    raw = {"bm25": {"A": 0.0, "B": 0.0}, "dense": {"A": -0.1, "B": 0.3}}
    in_list = {"bm25": set(), "dense": {"A", "B"}}                       # BM25 matched nothing
    for arm in f.SCORE_ARMS:
        sc = f.arm_scores(arm, cands, raw, in_list)
        assert sc["A"]["n_bm25"] == sc["B"]["n_bm25"] == 0.0
        assert all(np.isfinite([v["fused"] for v in sc.values()]))
    assert f.arm_scores("B2", cands, raw, in_list)["B"]["n_dense"] == 1.0


def test_weight_is_fixed_half():
    assert f.WEIGHT_DENSE == 0.5 and f.THETA == {"bm25": 0.0, "dense": -1.0}
    assert f.frozen_config()["weight_search"] is False


def test_order_documents_tie_rule():
    fused = {"A": 0.5, "B": 0.5, "C": 0.5, "D": 0.9}
    best = {"A": (2, 10), "B": (1, 30), "C": (1, 20), "D": (5, 1)}
    assert f.order_documents(fused, best) == ["D", "C", "B", "A"]     # -F, best rank, chunk position


def test_list_documents_and_best_rank():
    doc = {0: "X", 1: "X", 2: "Y", 3: "Z"}.get
    lst = f.list_documents([(1, 9.0), (0, 8.0), (2, 7.0)], doc)
    assert lst == [("X", 1, 9.0), ("Y", 2, 7.0)]
    best = f.best_rank_position({"bm25": lst, "dense": f.list_documents([(3, .9), (2, .8)], doc)})
    assert best == {"X": (1, 1), "Y": (2, 2), "Z": (1, 3)}


def test_imputation_invariant_gate():
    lists = {"bm25": [("A", 0, 5.0), ("B", 1, 2.0)], "dense": [("A", 0, 0.6)]}
    ok = {"bm25": {"A": 5.0, "B": 2.0, "C": 1.5}, "dense": {"A": 0.6, "B": 0.5, "C": 0.1}}
    assert f.imputation_violations(ok, lists) == []
    bad = {"bm25": {"A": 5.0, "B": 2.0, "C": 3.0}, "dense": {"A": 0.59, "B": 0.5, "C": 0.1}}
    v = f.imputation_violations(bad, lists)
    assert any("imputed" in x and "C" in x for x in v) and any("raw" in x and "dense:A" in x for x in v)


def test_hn_metrics():
    assert f.hn_above_first_relevant(["H", "X", "R"], ["R"], ["H"]) == 1
    assert f.hn_above_first_relevant(["R", "H"], ["R"], ["H"]) == 0
    assert f.hn_margin(["R", "X", "H"], ["R"], ["H"]) == 2 and f.hn_margin(["H", "R"], ["R"], ["H"]) == -1
    assert f.hn_margin(["R"], ["R"], ["H"]) is None


def test_hn_decrease_counts_as_better():
    base = {"G001": {"hn_all@5": 2, "mrr@5": 0.5}, "G002": {"hn_all@5": 0, "mrr@5": 1.0}}
    other = {"G001": {"hn_all@5": 1, "mrr@5": 1.0}, "G002": {"hn_all@5": 1, "mrr@5": 0.5}}
    hn = f.paired_compare(base, other, ["G001", "G002"], "hn_all@5")
    assert hn["better"] == ["G001"] and hn["worse"] == ["G002"] and hn["higher_is_better"] is False
    mrr = f.paired_compare(base, other, ["G001", "G002"], "mrr@5")
    assert mrr["better"] == ["G001"] and mrr["worse"] == ["G002"]
    assert all(f.HIGHER_IS_BETTER[m] is False for m in f.HIGHER_IS_BETTER if m.startswith("hn"))


def test_top_k_moves():
    m = f.top_k_moves(["A", "B", "C"], ["A", "H", "B"], {"H": "HN"}, k=2)
    assert m == {"entered": [("H", "HN")], "left": [("B", "")]}


def test_power_record_and_validity():
    s = f.power_status()
    assert {"time", "ac_online", "battery_percent", "source"} <= set(s)
    assert f.latency_valid([{"ac_online": True}, {"ac_online": True}]) is True
    assert f.latency_valid([{"ac_online": True}, {"ac_online": False}]) is False
    assert f.latency_valid([]) is False


def test_power_scheme_never_raises_on_console_encoding():
    assert f.decode_console(None) is None and f.decode_console(b"") is None
    cp949 = "전원 구성표 GUID: 381b4222 (균형 조정)".encode("cp949")
    assert "381b4222" in f.decode_console(cp949)
    assert f.decode_console(b"\xff\xfe\xc0") is not None
    s = f.power_scheme()
    assert s is None or isinstance(s, str)


def test_frozen_config_deterministic_and_scoped():
    cfg = f.frozen_config()
    assert json.dumps(cfg, sort_keys=True) == json.dumps(f.frozen_config(), sort_keys=True)
    assert set(cfg["arms"]) == {"B0", "B1", "B2a", "B2", "B3", "B4"}
    assert "G036" not in f.FOCUS_QUERIES and any("G036" in x for x in cfg["not_used"])
    assert "no thresholds" in cfg["latency"] and "not verified" in cfg["acl"]
    assert cfg["dbsf_clipping"] is False and "NaN" in cfg["degenerate_denominator"]
