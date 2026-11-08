"""X10 offline evaluation: candidate cut-off Top5/10/20/30 for X4-a and X8-c (Dev24 overlay). No retrieval is run.

  PYTHONPATH=ai;backend python -m rag_x10

Input: storage/rag/dev24/x9-full-rrf-order.json (full document-RRF orders produced before reranking, BM25/dense
top-100 chunks, RRF k=60). Verified against the stored X8-c evaluation (Top10 and relevant/HN ranks for both arms)
and against the Dev24 Recall@10 baselines. Neutral documents (overlay) are removed before scoring. No reranker.
"""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics as st
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ai"), str(ROOT / "backend")]
OUT = ROOT / "storage" / "rag" / "dev24"
KS = (5, 10, 20, 30)
ARMS = ("x4a", "x8c")
FOCUS = {"G011": ["DOC-091"], "G015": ["DOC-036", "DOC-037"], "G023": ["DOC-094"], "G024": ["DOC-100"],
         "G027": ["DOC-077"], "G029": ["DOC-036", "DOC-042"]}


def main():
    out_path = OUT / "x10-dev24-eval.json"
    if out_path.exists():
        raise SystemExit("x10-dev24-eval.json exists; refusing to overwrite")
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_fusion.__main__ import dev_extra_labels
    xlsx = next((ROOT / "backend" / "dummy_data").glob("*.xlsx"))
    gold = {q.query_id: q for q in load_dev_gold(xlsx).queries}
    hard = {k: set(v) for k, v in dev_extra_labels(xlsx).items()}
    ov = json.loads((OUT / "gold-overlay.json").read_text(encoding="utf-8"))
    ids = [q for q in sorted(gold) if q not in ov["excluded_queries"]]
    rel = {q: set(ov["relevant_overrides"].get(q, gold[q].relevant_documents)) for q in ids}
    neutral = ov["neutral_documents"]
    full = json.loads((OUT / "x9-full-rrf-order.json").read_text(encoding="utf-8"))
    stored = json.loads((OUT / "x8c-dev24-eval.json").read_text(encoding="utf-8"))["per_query"]

    rank_lists = {}
    for arm in ARMS:
        for q in ids:
            ranking = [d for d in full[f"{arm}|{q}"] if d not in neutral.get(q, [])]
            if ranking[:10] != stored[q][arm]["top10"]:
                raise AssertionError(f"{arm}|{q}: Top10 differs from stored record")
            for d, r in stored[q][arm]["rank"].items():
                if (ranking.index(d) + 1 if d in ranking else None) != r:
                    raise AssertionError(f"{arm}|{q} {d}: rank differs from stored record")
            rank_lists[(arm, q)] = ranking

    rows, summary = {arm: {} for arm in ARMS}, {}
    for arm in ARMS:
        for q in ids:
            ranking = rank_lists[(arm, q)]
            m = {"candidates": len(ranking)}
            for k in KS:
                s = score_query(rel[q], ranking[:k], k)
                top = set(ranking[:k])
                m |= {f"recall@{k}": s.recall, f"mrr@{k}": s.mrr, f"ndcg@{k}": s.ndcg,
                      f"hit@{k}": int(bool(top & rel[q])), f"hn@{k}": len(top & hard.get(q, set())),
                      f"found@{k}": len(top & rel[q])}
            m["relevant_rank"] = {d: (ranking.index(d) + 1 if d in ranking else None) for d in sorted(rel[q])}
            m["hn_rank"] = {d: (ranking.index(d) + 1 if d in ranking else None) for d in sorted(hard.get(q, set()))}
            rows[arm][q] = m
        s = {}
        for k in KS:
            for name in ("recall", "hit", "mrr", "ndcg"):
                s[f"{name}@{k}"] = round(st.fmean(rows[arm][q][f"{name}@{k}"] for q in ids), 4)
            s[f"hn@{k}_total"] = sum(rows[arm][q][f"hn@{k}"] for q in ids)
            s[f"hn@{k}_mean"] = round(st.fmean(rows[arm][q][f"hn@{k}"] for q in ids), 4)
            s[f"found@{k}_total"] = sum(rows[arm][q][f"found@{k}"] for q in ids)
        summary[arm] = s
    repro = {"x4a_recall@10": summary["x4a"]["recall@10"], "x8c_recall@10": summary["x8c"]["recall@10"],
             "matches_dev24": summary["x4a"]["recall@10"] == 0.8819 and summary["x8c"]["recall@10"] == 0.9236}

    burden = {}
    for arm in ARMS:
        b = {}
        for lo, hi in ((10, 20), (10, 30), (20, 30)):
            added = [min(len(rank_lists[(arm, q)]), hi) - min(len(rank_lists[(arm, q)]), lo) for q in ids]
            new_rel = sum(rows[arm][q][f"found@{hi}"] - rows[arm][q][f"found@{lo}"] for q in ids)
            new_hn = sum(rows[arm][q][f"hn@{hi}"] - rows[arm][q][f"hn@{lo}"] for q in ids)
            q_new = [q for q in ids if rows[arm][q][f"found@{hi}"] > rows[arm][q][f"found@{lo}"]]
            q_full = [q for q in ids if rows[arm][q][f"recall@{hi}"] == 1 and rows[arm][q][f"recall@{lo}"] < 1]
            b[f"top{lo}_to_top{hi}"] = {"added_docs_total": sum(added), "added_docs_per_query": round(st.fmean(added), 2),
                                        "new_relevant": new_rel, "new_hard_negatives": new_hn,
                                        "queries_with_new_relevant": q_new, "queries_newly_complete": q_full,
                                        "added_docs_per_new_relevant": round(sum(added) / new_rel, 1) if new_rel else None}
        burden[arm] = b
    focus = {q: {d: {arm: {"rank": rows[arm][q]["relevant_rank"][d],
                           **{f"in_top{k}": (rows[arm][q]["relevant_rank"][d] or 999) <= k for k in (10, 20, 30)},
                           "candidates": rows[arm][q]["candidates"]} for arm in ARMS} for d in docs} for q, docs in FOCUS.items()}
    beyond30 = {arm: [(q, d, r) for q in ids for d, r in rows[arm][q]["relevant_rank"].items() if r is None or r > 30]
                for arm in ARMS}
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "source": "storage/rag/dev24/x9-full-rrf-order.json (verified vs x8c-dev24-eval.json)",
              "overlay_sha256": hashlib.sha256((OUT / "gold-overlay.json").read_bytes()).hexdigest(),
              "queries": len(ids), "reproduction": repro, "summary": summary, "burden": burden, "focus": focus,
              "relevant_beyond_top30": beyond30, "per_query": rows}
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("queries", "reproduction", "summary", "burden", "focus", "relevant_beyond_top30")},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
