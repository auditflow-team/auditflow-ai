"""X2 stage 3 (CPU .venv): evaluate frozen-candidate rerank scores against Gold dev 30 (labels used only here).

  PYTHONPATH=ai;backend python ai/rag_rerank/evaluate.py --candidates storage/rag/rerank/candidates.json \
      --sha256 <hex> --gold <xlsx> --scores storage/rag/rerank/scores-gpu-dedupe.json \
      --legacy storage/rag/rerank/scores-gpu-legacy.json --out storage/rag/rerank/x2-eval.json
No rule/parameter is changed here; this only scores and analyses already-fixed rankings.
"""

import argparse
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ai"), str(ROOT / "backend")]

from rag_rerank.common import ARMS, TOP_K, load_candidates, rerank, sha256_file  # noqa: E402

METRICS = ("recall@5", "mrr@5", "ndcg@5")


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--candidates", type=Path, required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--gold", type=Path, required=True)
    p.add_argument("--scores", type=Path, required=True)
    p.add_argument("--legacy", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)

    from rag_step1.gold import load_dev_gold
    from rag_fusion.__main__ import bootstrap_ci, dev_extra_labels, score, sign_test

    data = load_candidates(args.candidates, args.sha256)
    if sha256_file(args.gold) != data["meta"]["gold_sha256"]:
        raise ValueError("Gold file differs from the one used to build candidates")
    gold = load_dev_gold(args.gold)
    queries = {q.query_id: q for q in gold.queries}
    if any(q.split != "dev" for q in queries.values()):
        raise ValueError("dev only")
    hard = dev_extra_labels(args.gold)
    entries = {e["query_id"]: e for e in data["queries"]}
    if set(entries) != set(queries):
        raise ValueError("Candidate queries differ from Gold dev")
    sc = json.loads(args.scores.read_text(encoding="utf-8"))
    if sc["candidates_sha256"] != args.sha256 or not sc["environment"].get("dedupe_text"):
        raise ValueError("Main score file must be option b (dedupe_text) from this candidate file")
    legacy = json.loads(args.legacy.read_text(encoding="utf-8")) if args.legacy else None
    chunks = data["chunks"]
    ids = sorted(entries)

    ranked = {"baseline": {i: [(d["doc_key"], d["rrf_score"], d["rep_chunk"]) for d in entries[i]["rrf_order"]]
                           for i in ids}}
    for arm in ARMS:
        ranked[arm] = {i: rerank(entries[i], arm, sc["scores"][arm][i]) for i in ids}
    rel = {i: set(queries[i].relevant_documents) for i in ids}
    top = {c: {i: [d for d, _, _ in ranked[c][i][:TOP_K]] for i in ids} for c in ranked}
    per_query = {c: {i: score(rel[i], top[c][i]) for i in ids} for c in ranked}

    def rank_of(cond, i, doc):
        order = [d for d, _, _ in ranked[cond][i]]
        return order.index(doc) + 1 if doc in order else None

    summary = {c: {m: round(float(np.mean([per_query[c][i][m] for i in ids])), 4) for m in METRICS} for c in ranked}
    changes = {}
    for c, ref in (("A", "baseline"), ("B", "baseline"), ("B", "A")):
        key = f"{c}_vs_{ref}"
        changes[key] = {}
        for m in METRICS:
            d = [per_query[c][i][m] - per_query[ref][i][m] for i in ids]
            up = [i for i, x in zip(ids, d) if x > 1e-12]
            dn = [i for i, x in zip(ids, d) if x < -1e-12]
            changes[key][m] = {"delta": round(float(np.mean(d)), 4), "improved": up, "worsened": dn,
                               "sign_test_p": sign_test(len(up), len(dn)), "bootstrap95": bootstrap_ci(d)}

    # Relevant-document accounting
    rows, missed_in, missed_out = [], [], []
    for i in ids:
        cand = {d for d, _, _ in ranked["baseline"][i]}
        for doc in sorted(rel[i]):
            r = {"query": i, "doc": doc, "in_candidates": doc in cand,
                 **{f"{c}_rank": rank_of(c, i, doc) for c in ranked}}
            for arm in ARMS:
                ev = next((pos for d, _, pos in ranked[arm][i] if d == doc), None)
                r[f"{arm}_evidence"] = chunks[str(ev)]["chunk_ref"] if ev is not None else None
            rows.append(r)
            if doc not in top["baseline"][i]:
                (missed_in if doc in cand else missed_out).append(r)
    gained = {a: [(r["query"], r["doc"]) for r in rows if r[f"{a}_rank"] and r[f"{a}_rank"] <= TOP_K
                  and not (r["baseline_rank"] and r["baseline_rank"] <= TOP_K)] for a in ARMS}
    lost = {a: [(r["query"], r["doc"]) for r in rows if r["baseline_rank"] and r["baseline_rank"] <= TOP_K
                and not (r[f"{a}_rank"] and r[f"{a}_rank"] <= TOP_K)] for a in ARMS}
    recovered_of_25 = {a: [(r["query"], r["doc"]) for r in missed_in if r[f"{a}_rank"] <= TOP_K] for a in ARMS}

    # Duplicate-text effects (option b) and legacy comparison
    dup = {}
    for arm in ARMS:
        boundary, shared_top5 = [], []
        for i in ids:
            r = ranked[arm][i]
            if len(r) > TOP_K and r[TOP_K - 1][1] == r[TOP_K][1]:
                group = [d for d, s, _ in r if s == r[TOP_K - 1][1]]
                boundary.append({"query": i, "tied_score": r[TOP_K][1], "tied_docs": group,
                                 "in_top5": [d for d in group if d in top[arm][i]],
                                 "relevant_in_group": sorted(set(group) & rel[i])})
            texts = {}
            for d, _, pos in r:
                texts.setdefault(chunks[str(pos)]["index_text"], []).append(d)
            for d, _, pos in r[:TOP_K]:
                same = texts[chunks[str(pos)]["index_text"]]
                if len(same) > 1:
                    shared_top5.append({"query": i, "doc": d, "evidence": chunks[str(pos)]["chunk_ref"],
                                        "same_text_docs": same})
        dup[arm] = {"exact_tie_across_rank5": boundary, "top5_evidence_text_shared": shared_top5}
    legacy_cmp = None
    if legacy:
        legacy_cmp = {}
        for arm in ARMS:
            diffs = []
            for i in ids:
                lt = [d for d, _, _ in rerank(entries[i], arm, legacy["scores"][arm][i])[:TOP_K]]
                if lt != top[arm][i]:
                    diffs.append({"query": i, "legacy_top5": lt, "option_b_top5": top[arm][i],
                                  "set_equal": set(lt) == set(top[arm][i]),
                                  "metrics_legacy": score(rel[i], lt), "metrics_option_b": per_query[arm][i]})
            legacy_cmp[arm] = diffs

    # B multi-chunk effect: evidence differs from A's representative chunk
    multi = {}
    for i in ids:
        a_ev = {d: pos for d, _, pos in ranked["A"][i]}
        multi[i] = [{"doc": d, "A_evidence": chunks[str(a_ev[d])]["chunk_ref"], "B_evidence": chunks[str(pos)]["chunk_ref"],
                     "relevant": d in rel[i]} for d, _, pos in ranked["B"][i][:TOP_K] if pos != a_ev[d]]
    hn = {c: sum(1 for i in ids for d in top[c][i] if d in set(hard.get(i, []))) for c in ranked}

    def view(pos):
        c = chunks[str(pos)]
        return {"chunk": c["chunk_ref"], "section": c["section_path"], "text": " ".join(c["index_text"].split())[:300]}
    detail = {i: {"query": entries[i]["query"], "query_type": queries[i].query_type, "relevant": sorted(rel[i]),
                  "hard_negatives": hard.get(i, []),
                  **{c: [{"doc": d, "score": round(s, 6), "rel": d in rel[i], **view(pos)} for d, s, pos in ranked[c][i][:TOP_K]]
                     for c in ranked},
                  "metrics": {c: per_query[c][i] for c in ranked}} for i in ids}
    report = {"candidates_sha256": args.sha256, "gold_sha256": data["meta"]["gold_sha256"], "split": "dev",
              "holdout_used": False, "offline_no_acl": True, "score_environment": sc["environment"],
              "summary": summary, "changes": changes, "gained": gained, "lost": lost,
              "missed_baseline_in_candidates": missed_in, "missed_baseline_not_in_candidates": missed_out,
              "recovered_of_in_candidate_misses": recovered_of_25, "relevant_rows": rows,
              "duplicates": dup, "legacy_vs_option_b_top5": legacy_cmp, "b_multichunk_top5": multi,
              "hard_negatives_in_top5": hn, "timings": {a: {k: v for k, v in t.items() if k != "per_query"}
                                                       for a, t in sc["timings"].items()},
              "memory": sc["memory"], "per_query": detail}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"summary": summary,
                      "deltas": {k: {m: v[m]["delta"] for m in METRICS} for k, v in changes.items()},
                      "gained": {a: len(v) for a, v in gained.items()}, "lost": {a: len(v) for a, v in lost.items()},
                      "missed_in_candidates": len(missed_in), "missed_not_in_candidates": len(missed_out),
                      "recovered_of_in_candidate": {a: len(v) for a, v in recovered_of_25.items()},
                      "legacy_top5_differences": {a: len(v) for a, v in (legacy_cmp or {}).items()},
                      "hard_negatives_in_top5": hn}, indent=1))


if __name__ == "__main__":
    main()
