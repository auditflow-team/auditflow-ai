"""Dev24 re-evaluation of the EXISTING X4-a rankings with a local Gold overlay (no retrieval change, no API)."""
import csv, hashlib, json, statistics as st, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path[:0] = ["ai", "backend"]
from rag_step1.gold import load_dev_gold
from rag_step1.metrics import score_query
from rag_fusion.__main__ import dev_extra_labels

S = Path(sys.argv[1])
OUT = Path("storage/rag/dev24")
OUT.mkdir(parents=True, exist_ok=True)
for name in ("gold-overlay.json", "x4a-dev24-eval.json"):
    if (OUT / name).exists():
        raise SystemExit(f"{name} already exists; refusing to overwrite")

xlsx = next(Path("backend/dummy_data").glob("*.xlsx"))
gold = {q.query_id: q for q in load_dev_gold(xlsx).queries}          # dev rows only
hard = {k: set(v) for k, v in dev_extra_labels(xlsx).items()}       # dev rows only
EXCLUDED = ["G006", "G017", "G018", "G019", "G020", "G026"]
OVERRIDES = {"G021": ["DOC-071", "DOC-072", "DOC-094"], "G022": ["DOC-071", "DOC-072"],
             "G023": ["DOC-021", "DOC-027", "DOC-094"], "G025": ["DOC-003", "DOC-007", "DOC-037"],
             "G029": ["DOC-036", "DOC-042"]}
NEUTRAL = {"G025": ["DOC-014"]}
overlay = {"version": "dev24-overlay-v1", "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "base_gold_xlsx": xlsx.name, "base_gold_sha256": hashlib.sha256(xlsx.read_bytes()).hexdigest(),
           "decided_by": "user review (2026-11-08)", "excluded_queries": EXCLUDED,
           "relevant_overrides": OVERRIDES, "neutral_documents": NEUTRAL,
           "neutral_rule": "removed from the ranking before scoring (occupies no Top-k slot); sensitivity: kept as non-relevant",
           "unchanged": "all other dev queries keep their original relevant_doc_ids and hard_negative_doc_ids",
           "holdout": "not read"}
(OUT / "gold-overlay.json").write_text(json.dumps(overlay, ensure_ascii=False, indent=1), encoding="utf-8")

# Rankings: full X4-a fused order (reproduced earlier, read-only); verify against stored X4-a records
cands = json.load(open(S / "x7-cands.json", encoding="utf-8"))["queries"]
x4 = json.load(open("storage/rag/x4/x4-eval.json", encoding="utf-8"))
stored_rank = {(r["query"], r["doc"]): r["x4a100"] for r in x4["rank_rows"]}
for q in gold:
    assert cands[q]["fused"][:10] == x4["per_query"]["x4a100"][q]["top10"], f"{q} top10 differs"
    for d in gold[q].relevant_documents:
        r = cands[q]["fused"].index(d) + 1 if d in cands[q]["fused"] else None
        assert r == stored_rank[(q, d)], f"{q} {d} rank differs"
ranking_check = "full fused rankings match stored X4-a top10 and relevant-doc ranks for all 30 dev queries"

ids30 = sorted(gold)
ids25 = [q for q in ids30 if q not in {"G006", "G018", "G019", "G020", "G026"}]
ids24 = [q for q in ids30 if q not in EXCLUDED]
orig_rel = {q: set(gold[q].relevant_documents) for q in ids30}
new_rel = {q: set(OVERRIDES.get(q, orig_rel[q])) for q in ids30}

# Hard negative conflict check (overlay relevant vs existing hard negatives; neutral vs either)
conflicts = []
for q in ids24:
    for d in new_rel[q] & hard.get(q, set()):
        conflicts.append({"query": q, "doc": d, "issue": "overlay relevant doc is a hard negative"})
    for d in NEUTRAL.get(q, []):
        if d in hard.get(q, set()) or d in new_rel[q]:
            conflicts.append({"query": q, "doc": d, "issue": "neutral doc is also relevant/hard negative"})
cross = [{"query": q, "doc": d, "also_hard_negative_in": sorted(o for o in ids24 if d in hard.get(o, set()))}
         for q in OVERRIDES for d in sorted(set(OVERRIDES[q]) - orig_rel[q])]


def evaluate(ids, rel, neutral=None):
    """neutral: {query: [docs]} removed from the ranking before scoring (overlay only); None = original Gold, no removal."""
    neutral = neutral or {}
    rows = {}
    for q in ids:
        ranking = [d for d in cands[q]["fused"] if d not in neutral.get(q, [])]
        m = {}
        for k in (5, 10):
            s = score_query(rel[q], ranking[:k], k)
            m[f"recall@{k}"], m[f"mrr@{k}"], m[f"ndcg@{k}"] = s.recall, s.mrr, s.ndcg
            m[f"hn@{k}"] = len(set(ranking[:k]) & hard.get(q, set()))
        m["top10"] = ranking[:10]
        m["relevant_ranks"] = {d: (ranking.index(d) + 1 if d in ranking else None) for d in sorted(rel[q])}
        m["hard_negative_ranks"] = {d: (ranking.index(d) + 1 if d in ranking else None) for d in sorted(hard.get(q, set()))}
        rows[q] = m
    summ = {k: round(st.fmean(rows[q][k] for q in ids), 4) for k in ("recall@5", "recall@10", "mrr@10", "ndcg@10")}
    summ |= {"hn@5_total": sum(rows[q]["hn@5"] for q in ids), "hn@10_total": sum(rows[q]["hn@10"] for q in ids),
             "hn@5_mean": round(st.fmean(rows[q]["hn@5"] for q in ids), 4), "hn@10_mean": round(st.fmean(rows[q]["hn@10"] for q in ids), 4),
             "queries": len(ids), "relevant_docs": sum(len(rel[q]) for q in ids)}
    return summ, rows


s30, _ = evaluate(ids30, orig_rel)
s25, _ = evaluate(ids25, orig_rel)
s24o, r24o = evaluate(ids24, orig_rel)
s24, r24 = evaluate(ids24, new_rel, NEUTRAL)
s24_keep, r24_keep = evaluate(ids24, new_rel, None)

checks = {
    "1_dev24_count": len(ids24) == 24,
    "2_excluded_absent": not (set(EXCLUDED) & set(r24)),
    "3_overrides_applied": all(new_rel[q] == set(v) for q, v in OVERRIDES.items()),
    "4_others_unchanged": all(new_rel[q] == orig_rel[q] for q in ids24 if q not in OVERRIDES),
    "5_neutral_not_relevant_or_hn": "DOC-014" not in new_rel["G025"] and "DOC-014" not in hard.get("G025", set())
                                    and "DOC-014" not in r24["G025"]["top10"],
    "6_rankings_unchanged": ranking_check,
    "7_metric_recheck": all(abs(r24[q]["recall@10"] - (len(set(r24[q]["top10"]) & new_rel[q]) / len(new_rel[q]))) < 1e-12 for q in ids24),
    "stored_dev30_summary_reproduced": all(abs(s30[k] - x4["summary"]["x4a100"][k]) < 5e-5 for k in ("recall@5", "recall@10", "mrr@10", "ndcg@10")),
}
change = [{"query": q, "orig_relevant": sorted(orig_rel[q]), "new_relevant": sorted(new_rel[q]),
           "recall@10_orig": round(r24o[q]["recall@10"], 4), "recall@10_new": round(r24[q]["recall@10"], 4)}
          for q in ids24 if new_rel[q] != orig_rel[q] or q in NEUTRAL]
report = {"generated_at": overlay["created_at"], "overlay": "storage/rag/dev24/gold-overlay.json",
          "overlay_sha256": hashlib.sha256((OUT / "gold-overlay.json").read_bytes()).hexdigest(),
          "retrieval": "X4-a: BM25 top-100 + dense top-100 chunks, document RRF k=60, Scope ON, stored embeddings/index (unchanged)",
          "summary": {"dev30_original_gold": s30, "dev25_original_gold": s25, "dev24_original_gold": s24o,
                      "dev24_overlay": s24, "dev24_overlay_neutral_kept_as_nonrelevant": s24_keep},
          "checks": checks, "hard_negative_conflicts": conflicts, "added_docs_hard_negative_elsewhere": cross,
          "gold_change_effect": change, "per_query_dev24_overlay": r24}
(OUT / "x4a-dev24-eval.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
with open(OUT / "x4a-dev24-per-query.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["query_id", "recall@5", "recall@10", "mrr@10", "ndcg@10", "hn@5", "hn@10", "relevant_ranks", "top10"])
    for q in ids24:
        m = r24[q]
        w.writerow([q, round(m["recall@5"], 4), round(m["recall@10"], 4), round(m["mrr@10"], 4), round(m["ndcg@10"], 4),
                    m["hn@5"], m["hn@10"], json.dumps(m["relevant_ranks"]), " ".join(m["top10"])])
print(json.dumps({"summary": report["summary"], "checks": checks, "conflicts": conflicts, "cross": cross,
                  "gold_change_effect": change,
                  "below_1": {q: {d: r for d, r in r24[q]["relevant_ranks"].items() if r is None or r > 10}
                              for q in ids24 if r24[q]["recall@10"] < 1},
                  "G025_neutral_sensitivity": {k: round(r24_keep["G025"][k], 4) for k in ("recall@10", "mrr@10", "ndcg@10")} | {"top10_kept": r24_keep["G025"]["top10"]},
                  "G025_neutral_removed": {k: round(r24["G025"][k], 4) for k in ("recall@10", "mrr@10", "ndcg@10")} | {"top10": r24["G025"]["top10"]}},
                 ensure_ascii=False, indent=1))
