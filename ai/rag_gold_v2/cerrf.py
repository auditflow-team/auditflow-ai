"""Gold v2 E5 experiment: cross-encoder as a third RRF voter over the E0 Top 10 (CE-RRF@10), Dev30 only.

  $env:PYTHONPATH='ai;backend'
  python -m rag_gold_v2.cerrf freeze --out storage/rag/gold-v2/cerrf/config.json --expected storage/rag/gold-v2/cerrf/expected.json
  $env:HF_HUB_OFFLINE='1'
  python -m rag_gold_v2.cerrf run --sha256 <hex> --e1-report <e1-report.json> --env-file .env.rag-local \
      --gold <xlsx> --cache <hf hub> --out storage/rag/gold-v2/cerrf

Pre-registered design (frozen with the sha256 of this file, rag_gold_v2/__main__.py and the expected-result file):
- E0 unchanged: BM25 + Dense chunk top 50 (Scope mask first), document rank = first-appearing chunk, document RRF k=60,
  ties (best rank, chunk position). The representative chunk of each document is E0's.
- Cross-encoder (same as E1): BAAI/bge-reranker-v2-m3 @ 953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e, CUDA, float32,
  max_length 512, batch 32, CrossEncoder default activation. Pair = (query, title + "\\n" + representative chunk text).
- Only the E0 fused Top 10 is scored; CE rank 1..10 by score desc, ties by E0 rank.
- Final: Top 10 documents re-sorted by E0 RRF + 1/(60 + CE rank); ties by (best rank among BM25 / Dense / CE, E0 rank).
  Documents ranked 11+ keep the E0 order (so Recall@10 and HN@10 equal E0 by construction).
- Not used: approval_status, version, effective dates, disclosure_class, Gold/workbook labels.
- Gates (stop on failure): config + code + expected-file hashes; control == committed E0 reference; CE scores ==
  stored E1 scores for the E0 Top 10 (max abs diff <= 1e-4); final Top 10 == the expected file (both Scopes).
- Success criteria (both Scopes): Recall@10 == 1.000 and Recall@5 >= 0.983; HN@5 and HN@10 <= E0; no relevant
  document moves down; MRR@5 > 0.933; CE latency p95 <= 500 ms per query (GPU).
Read-only corpus session; no DB write, no re-index, no re-embedding; holdout never parsed; offline_no_acl like E0.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from math import comb
import os
from pathlib import Path
import statistics
import time

from rag_gold_v2.__main__ import (DEPTH, EXPERIMENT, KS, LABEL_REVIEW_PENDING, REFERENCE_PATH, ROOT, SCOPES,
                                  TorchEncoder, compare_to_reference, dev_hard_negatives, gpu_info, query_metrics,
                                  sha256_file, write_json)

CONFIG_VERSION = "gold-v2-e5-cerrf10-v1"
E0_CONFIG_SHA256 = "fb94c546f64ea07c71b67ccaa0489e93614af14aac2ab4580cf7a30717a8f7de"
E1_REPORT_SHA256 = "123c6e83cbd29155318b05338f4246d19758791fb97ab6b2b8e83cdc162bb206"
RERANKER_ID = "BAAI/bge-reranker-v2-m3"
RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
MAX_LENGTH, BATCH_SIZE, TOP_N, RRF_K = 512, 32, 10, 60
CE_TOLERANCE = 1e-4
METRICS = tuple(f"{n}@{k}" for k in KS for n in ("hit", "recall", "mrr", "ndcg"))
CODE_FILES = ("ai/rag_gold_v2/cerrf.py", "ai/rag_gold_v2/__main__.py")
SUCCESS = {"recall@10": 1.0, "recall@5_min": 0.9833, "mrr@5_gt": 0.9333,
           "hn_max": {"on": {5: 11, 10: 19}, "off": {5: 18, 10: 29}}, "ce_p95_ms_max": 500.0}


def code_hashes() -> dict:
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in CODE_FILES}


def frozen_config(expected_sha256: str) -> dict:
    return {"version": CONFIG_VERSION, "gold": "Gold Set v2, split=dev only (30)", "experiment": EXPERIMENT,
            "code_sha256": code_hashes(), "expected_sha256": expected_sha256, "e1_report_sha256": E1_REPORT_SHA256,
            "e0": {"config_sha256": E0_CONFIG_SHA256, "lists": ["bm25", "dense"], "depth_chunks": DEPTH, "rrf_k": RRF_K},
            "cross_encoder": {"model": RERANKER_ID, "revision": RERANKER_REVISION, "device": "cuda", "dtype": "float32",
                              "max_length": MAX_LENGTH, "batch_size": BATCH_SIZE, "activation": "CrossEncoder default",
                              "pair": "query, title + '\\n' + E0 representative chunk text", "scored": f"E0 top {TOP_N}",
                              "rank_ties": "E0 rank"},
            "fusion": {"score": "E0 RRF + 1/(k + CE rank) for the Top 10", "k": RRF_K,
                       "ties": "(best rank among bm25/dense/ce, E0 rank)", "rank_11_plus": "E0 order"},
            "gates": ["hashes", "control == E0 reference", f"CE scores == E1 stored (<= {CE_TOLERANCE})",
                      "final Top 10 == expected file"],
            "success": {"recall@10": SUCCESS["recall@10"], "recall@5_min": SUCCESS["recall@5_min"],
                        "mrr@5_gt": SUCCESS["mrr@5_gt"], "hn_max": {s: {str(k): v for k, v in d.items()}
                                                                   for s, d in SUCCESS["hn_max"].items()},
                        "no_relevant_rank_drop": True, "ce_p95_ms_max": SUCCESS["ce_p95_ms_max"]},
            "scopes": list(SCOPES), "metrics": list(METRICS), "label_review_pending": list(LABEL_REVIEW_PENDING),
            "excluded_queries": [], "not_used": ["Holdout rows", "RAG검증연결 sheet", "approval/version/date/disclosure"]}


def ce_ranks(top_docs: list[str], scores: dict) -> dict:
    order = sorted(top_docs, key=lambda d: (-scores[d], top_docs.index(d)))
    return {d: i + 1 for i, d in enumerate(order)}


def cerrf_order(e0_rows: list[tuple[str, float, int, int | None, int | None]], ce_rank: dict, k: int = RRF_K) -> list[str]:
    """e0_rows: [(doc, e0_rrf, e0_rank, bm25_rank, dense_rank)] in E0 order. Re-sorts the Top N only."""
    top = e0_rows[:TOP_N]
    key = {}
    for doc, rrf, e0_rank, b, d in top:
        best = min(v for v in (b, d, ce_rank[doc]) if v)
        key[doc] = (-(rrf + 1 / (k + ce_rank[doc])), best, e0_rank)
    return sorted((r[0] for r in top), key=lambda x: key[x]) + [r[0] for r in e0_rows[TOP_N:]]


def sign_test(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    return round(min(1.0, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2 ** n), 4)


def bootstrap_ci(deltas, n=10000, seed=0):
    import numpy as np
    rng = np.random.default_rng(seed)
    d = np.asarray(deltas, dtype=float)
    means = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def latency(values):
    o = sorted(values)
    return {"p50_ms": round(statistics.median(o), 2), "p95_ms": round(o[max(0, round(.95 * len(o)) - 1)], 2),
            "max_ms": round(o[-1], 2)}


def cmd_freeze(args):
    if args.out.exists():
        raise FileExistsError(f"{args.out} exists; a frozen config is never rewritten")
    expected_sha = sha256_file(args.expected)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(frozen_config(expected_sha), ensure_ascii=False, indent=1, sort_keys=True),
                        encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    print(digest)


def cmd_run(args):
    t_start = time.perf_counter()
    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    expected_sha = sha256_file(args.expected)
    if json.loads(args.config.read_text(encoding="utf-8")) != json.loads(json.dumps(frozen_config(expected_sha), sort_keys=True)):
        raise ValueError("code, expected file or config differs from the frozen config")
    if (args.out / "cerrf-report.json").exists():
        raise FileExistsError("cerrf-report.json exists; refusing to overwrite")
    if sha256_file(args.e1_report) != E1_REPORT_SHA256:
        raise ValueError("E1 report differs from the recorded one")
    e1 = json.loads(args.e1_report.read_text(encoding="utf-8"))
    expected = json.loads(args.expected.read_text(encoding="utf-8"))
    reference = json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))

    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_service.compat import CorpusConfig, check_compatibility
    from rag_step2.corpus import load_corpus
    from rag_step2.retriever import Retriever
    from rag_step2.scope import UNRESTRICTED, scope_from_gold
    from sentence_transformers import CrossEncoder
    import torch

    if not torch.cuda.is_available():
        raise SystemExit("pre-registered on CUDA; CUDA not available")
    load_environment(args.env_file)
    gold_sha = sha256_file(args.gold)
    if gold_sha != reference["gold_sha256"]:
        raise ValueError("Gold file differs from the E0 reference")
    queries = list(load_dev_gold(args.gold).queries)
    if len(queries) != 30 or any(q.split != "dev" for q in queries):
        raise ValueError("Gold v2 dev 30 only")
    hard = dev_hard_negatives(args.gold)
    encoder = TorchEncoder(PINNED_REVISION, "cuda", args.cache)
    cc = CorpusConfig(reference["corpus"]["model_tag"], "structure-v1-800")
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], EXPERIMENT, cc.model_tag)
    compat = check_compatibility(cc, encoder, corpus)
    qvec = {q.query: encoder.encode_query(q.query) for q in queries}
    retriever = Retriever(corpus, lambda s: qvec[s])
    chunks = corpus.chunks
    doc_of = lambda p: chunks[p].document.doc_key  # noqa: E731
    docs = {}
    for ch in chunks:
        docs.setdefault(ch.document.doc_key, ch.document)

    t = time.perf_counter()
    ce = CrossEncoder(RERANKER_ID, revision=RERANKER_REVISION, device="cuda", max_length=MAX_LENGTH,
                      cache_folder=args.cache, local_files_only=True)
    ce.model.float()
    ce.model.eval()
    ce_load_s = round(time.perf_counter() - t, 3)

    def predict(pairs):
        torch.cuda.synchronize()
        s = time.perf_counter()
        scores = ce.predict(pairs, batch_size=BATCH_SIZE, show_progress_bar=False, convert_to_numpy=True)
        torch.cuda.synchronize()
        return [float(x) for x in scores], (time.perf_counter() - s) * 1000

    predict([("워밍업", "워밍업 문장")])  # kernel warm-up, excluded from latency
    per_query, lat, ce_diff, exp_diffs = {}, {s: [] for s in SCOPES}, [], []
    for q in queries:
        gscope, _ = scope_from_gold(q.metadata_filters)
        rel, hn = set(q.relevant_documents), set(hard[q.query_id])
        hn_scope = {h for h in hn if gscope.allows(docs[h])}
        entry = {"query_type": q.query_type, "label_review_pending": q.query_id in LABEL_REVIEW_PENDING,
                 "relevant": sorted(rel), "hard_negatives": sorted(hn)}
        for s in SCOPES:
            scope = UNRESTRICTED if s == "off" else gscope
            bm, de = {}, {}
            for target, mode in ((bm, "bm25"), (de, "dense")):
                for p, _ in retriever.rank_chunks(q.query, mode, scope, DEPTH):
                    target.setdefault(doc_of(p), len(target) + 1)
            fused = retriever.rank_chunks(q.query, "hybrid_doc", scope, DEPTH)
            rows = [(doc_of(p), sc, i + 1, bm.get(doc_of(p)), de.get(doc_of(p))) for i, (p, sc) in enumerate(fused)]
            e0_docs = [r[0] for r in rows]
            top = e0_docs[:TOP_N]
            rep = {doc_of(p): p for p, _ in fused[:TOP_N]}
            scores_list, ms = predict([(q.query, f"{docs[d].title}\n{chunks[rep[d]].text}") for d in top])
            lat[s].append(ms)
            scores = dict(zip(top, scores_list))
            stored = {x["doc"]: x["rerank_score"] for x in e1["per_query"][q.query_id][s]["e0"]["top10"]}
            if list(stored) != top:
                raise AssertionError(f"{q.query_id}/{s}: E1 stored Top 10 differs from E0")
            ce_diff.append(max(abs(scores[d] - stored[d]) for d in top))
            cr = ce_ranks(top, scores)
            final = cerrf_order(rows, cr)
            if final[:TOP_N] != expected["per_query"][q.query_id][s]["top10"]:
                exp_diffs.append(f"{q.query_id}/{s}")
            out = {}
            for arm, ranking in (("control", e0_docs), ("cerrf", final)):
                m = query_metrics(ranking, rel, hn, hn_scope, list(bm), list(de))
                m["top10"] = [{"doc": d, "tag": "RELEVANT" if d in rel else "HN" if d in hn else "",
                               "bm25_rank": bm.get(d), "dense_rank": de.get(d), "ce_rank": cr.get(d),
                               "ce_score": round(scores[d], 6) if d in scores else None} for d in ranking[:10]]
                m["ranking"] = ranking[:20]
                out[arm] = m
            entry[s] = out
        per_query[q.query_id] = entry

    control_like = {"config_sha256": E0_CONFIG_SHA256, "gold_sha256": gold_sha, "stored_model_tag": cc.model_tag,
                    "per_query": {i: {s: per_query[i][s]["control"] for s in SCOPES} for i in per_query}}
    e0_diffs = compare_to_reference(control_like, reference)
    gates = {"e0_reproduced": not e0_diffs, "ce_max_abs_diff": max(ce_diff),
             "ce_scores_match": max(ce_diff) <= CE_TOLERANCE, "expected_reproduced": not exp_diffs,
             "expected_differences": exp_diffs, "hashes": True}
    if e0_diffs or max(ce_diff) > CE_TOLERANCE or exp_diffs:
        write_json(args.out / "cerrf-gate-failed.json", gates | {"e0_differences": e0_diffs})
        raise SystemExit(f"STOP: gate failed {json.dumps(gates)}")

    ids = list(per_query)
    summary, verdict = {}, {}
    for s in SCOPES:
        summ = {}
        for arm in ("control", "cerrf"):
            rows = [per_query[i][s][arm] for i in ids]
            summ[arm] = {m: round(statistics.fmean(r[m] for r in rows), 4) for m in METRICS}
            for k in KS:
                summ[arm][f"hn_all@{k}_total"] = sum(r[f"hn_all@{k}"] for r in rows)
        stats = {}
        for m in METRICS:
            d = [per_query[i][s]["cerrf"][m] - per_query[i][s]["control"][m] for i in ids]
            up = [i for i, x in zip(ids, d) if x > 1e-12]
            dn = [i for i, x in zip(ids, d) if x < -1e-12]
            stats[m] = {"delta": round(statistics.fmean(d), 4), "improved": up, "worsened": dn,
                        "sign_test_p": sign_test(len(up), len(dn)), "bootstrap95": bootstrap_ci(d)}
        drops, changes = [], []
        for i in ids:
            a, b = per_query[i][s]["control"]["relevant_fused_ranks"], per_query[i][s]["cerrf"]["relevant_fused_ranks"]
            for d in a:
                if a[d] != b[d]:
                    changes.append((i, d, a[d], b[d]))
                    if b[d] is None or (a[d] is not None and b[d] > a[d]):
                        drops.append((i, d, a[d], b[d]))
        c = summ["cerrf"]
        checks = {"recall@10": c["recall@10"] >= SUCCESS["recall@10"], "recall@5": c["recall@5"] >= SUCCESS["recall@5_min"],
                  "hn@5": c["hn_all@5_total"] <= SUCCESS["hn_max"][s][5],
                  "hn@10": c["hn_all@10_total"] <= SUCCESS["hn_max"][s][10],
                  "no_relevant_drop": not drops, "mrr@5": c["mrr@5"] > SUCCESS["mrr@5_gt"],
                  "ce_p95": latency(lat[s])["p95_ms"] <= SUCCESS["ce_p95_ms_max"]}
        summary[s] = summ | {"stats": stats, "relevant_rank_changes": changes, "relevant_drops": drops,
                             "ce_latency": latency(lat[s])}
        verdict[s] = checks | {"pass": all(checks.values())}
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "code_sha256": code_hashes(), "expected_sha256": expected_sha, "e1_report_sha256": E1_REPORT_SHA256,
              "gold_sha256": gold_sha, "split": "dev", "holdout_used": False, "db_writes": False, "reindexed": False,
              "re_embedded": False, "gpu": gpu_info(), "compat_min_cosine": compat.min_cosine,
              "corpus_model_tag": cc.model_tag, "running_model_tag": encoder.spec.model_tag, "ce_load_s": ce_load_s,
              "gates": gates, "summary": summary, "verdict": verdict, "success_pass": all(v["pass"] for v in verdict.values()),
              "total_s": round(time.perf_counter() - t_start, 3), "per_query": per_query}
    write_json(args.out / "cerrf-report.json", report)
    print(json.dumps({"gates": gates, "verdict": verdict, "success_pass": report["success_pass"],
                      "summary": {s: {a: summary[s][a] for a in ("control", "cerrf")} | {"ce_latency": summary[s]["ce_latency"],
                                  "changes": summary[s]["relevant_rank_changes"], "stats_mrr5": summary[s]["stats"]["mrr@5"]}
                                  for s in SCOPES}, "total_s": report["total_s"]}, ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=ROOT / "storage/rag/gold-v2/cerrf/config.json")
    f.add_argument("--expected", type=Path, default=ROOT / "storage/rag/gold-v2/cerrf/expected.json")
    r = sub.add_parser("run")
    r.add_argument("--config", type=Path, default=ROOT / "storage/rag/gold-v2/cerrf/config.json")
    r.add_argument("--expected", type=Path, default=ROOT / "storage/rag/gold-v2/cerrf/expected.json")
    r.add_argument("--sha256", required=True)
    r.add_argument("--e1-report", type=Path, required=True)
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--gold", type=Path, required=True)
    r.add_argument("--cache", required=True)
    r.add_argument("--out", type=Path, default=ROOT / "storage/rag/gold-v2/cerrf")
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
