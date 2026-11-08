"""X2 probe check: CPU vs GPU scores on identical frozen pairs, and the resulting rerank Top 5 (label-free).

  python ai/rag_rerank/compare_probe.py --candidates storage/rag/rerank/candidates.json --sha256 <hex> \
      --cpu storage/rag/rerank/probe-cpu.json --gpu storage/rag/rerank/probe-gpu.json --out storage/rag/rerank/probe-compare.json
Tolerance (agreed before the probe): max |score_cpu - score_gpu| <= 1e-4.
"""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag_rerank.common import TOP_K, load_candidates, rerank  # noqa: E402

TOLERANCE = 1e-4


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--candidates", type=Path, required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--cpu", type=Path, required=True)
    p.add_argument("--gpu", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    data = load_candidates(args.candidates, args.sha256)
    cpu, gpu = (json.loads(x.read_text(encoding="utf-8")) for x in (args.cpu, args.gpu))
    for r in (cpu, gpu):
        if r["candidates_sha256"] != args.sha256:
            raise ValueError("Score file was produced from a different candidate file")
    entries = {e["query_id"]: e for e in data["queries"]}
    chunks = data["chunks"]
    result, overall = {}, 0.0
    for arm in sorted(set(cpu["scores"]) & set(gpu["scores"])):
        result[arm] = {}
        for qid in sorted(set(cpu["scores"][arm]) & set(gpu["scores"][arm])):
            sc, sg = cpu["scores"][arm][qid], gpu["scores"][arm][qid]
            if set(sc) != set(sg):
                raise ValueError(f"{arm}/{qid}: different pair sets")
            diffs = {pos: abs(sc[pos] - sg[pos]) for pos in sc}
            worst = max(diffs, key=diffs.get)
            overall = max(overall, diffs[worst])
            rc, rg = rerank(entries[qid], arm, sc), rerank(entries[qid], arm, sg)
            top_c, top_g = [d for d, _, _ in rc[:TOP_K]], [d for d, _, _ in rg[:TOP_K]]
            full_c, full_g = [d for d, _, _ in rc], [d for d, _, _ in rg]
            first_diff = next((i for i, (a, b) in enumerate(zip(full_c, full_g)) if a != b), None)
            explain = None
            if first_diff is not None:
                a, b = full_c[first_diff], full_g[first_diff]
                sa = {d: s for d, s, _ in rc}
                explain = {"rank": first_diff + 1, "cpu_doc": a, "gpu_doc": b,
                           "cpu_score_gap": sa[a] - sa[b], "max_abs_diff_query": diffs[worst]}
            gap = lambda r: (r[TOP_K - 1][1] - r[TOP_K][1]) if len(r) > TOP_K else None  # noqa: E731
            result[arm][qid] = {
                "pairs": len(sc), "max_abs_diff": diffs[worst], "worst_chunk": chunks[worst]["chunk_ref"],
                "mean_abs_diff": sum(diffs.values()) / len(diffs),
                "top5_cpu": top_c, "top5_gpu": top_g, "top5_set_equal": set(top_c) == set(top_g),
                "top5_order_equal": top_c == top_g, "full_order_equal": full_c == full_g,
                "first_full_order_difference": explain,
                "rank5_minus_rank6_cpu": gap(rc), "rank5_minus_rank6_gpu": gap(rg),
                "evidence_chunk_equal_top5": [e1 == e2 for (_, _, e1), (_, _, e2) in zip(rc[:TOP_K], rg[:TOP_K])],
                "top5_scores_cpu": [round(s, 6) for _, s, _ in rc[:TOP_K]],
            }
    passed = overall <= TOLERANCE and all(v["top5_order_equal"] for a in result.values() for v in a.values())
    report = {"tolerance": TOLERANCE, "overall_max_abs_diff": overall, "passed": passed,
              "cpu_env": cpu["environment"], "gpu_env": gpu["environment"], "per_arm": result}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"overall_max_abs_diff": overall, "passed": passed,
                      "per_arm": {a: {q: {k: v[k] for k in ("pairs", "max_abs_diff", "top5_order_equal",
                                                            "full_order_equal", "rank5_minus_rank6_cpu",
                                                            "rank5_minus_rank6_gpu")}
                                      for q, v in r.items()} for a, r in result.items()}}, indent=1))


if __name__ == "__main__":
    main()
