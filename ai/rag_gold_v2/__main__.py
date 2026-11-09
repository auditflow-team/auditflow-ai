"""Gold v2 E0 baseline: hybrid_doc, N=50 chunks, RRF k=60, Scope OFF/ON, Gold v2 Dev30 only.

  $env:PYTHONPATH='ai;backend'
  python -m rag_gold_v2 freeze --out storage/rag/gold-v2/e0/config.json
  $env:HF_HUB_OFFLINE='1'
  python -m rag_gold_v2 run --config storage/rag/gold-v2/e0/config.json --sha256 <hex> --env-file .env.rag-local \
      --gold backend/dummy_data/<xlsx> --cache <hf cache> --out storage/rag/gold-v2/e0
  python -m rag_gold_v2 gpu-check --cache <hf cache> --out storage/rag/gold-v2/e0   # BGE-M3 CUDA load test only
  python -m rag_gold_v2 verify --report storage/rag/gold-v2/e0/e0-report.json      # compare with the reference
  python -m rag_gold_v2 reference --report <e0-report.json> --out ai/rag_gold_v2/reference/e0-dev30.json

Pre-registered (config frozen + hashed before the run, not changed after seeing results):
- Corpus = the STORED STEP 1 structure corpus, named by its stored model tag via rag_service.compat.CorpusConfig.
  The running encoder must pass rag_service.compat.check_compatibility (compared spec fields equal + cosine probe on
  stored chunks >= threshold + query path agrees). Failure -> no ranking, failure report, exit 2. No re-indexing,
  no DB write (corpus session is read-only), no tag-check bypass.
- Ranking = the existing Retriever.rank_chunks(mode="hybrid_doc", depth=50) unchanged (document RRF k=60 over BM25 and
  dense chunk top-50, best chunk represents the document). Top 10 = first 10 documents. Top 5 must equal
  Retriever.search(top_k=5) (asserted).
- Scope OFF = unrestricted; Scope ON = rag_step2.scope.scope_from_gold(Gold metadata_filters).
- Metrics per query, k in {5, 10}: Hit (>=1 relevant in Top k), Recall, MRR (rag_step1.metrics.score_query; nDCG
  recorded too). Mean over all 30 queries. No query is excluded (label-review queries are only flagged).
- Hard negatives: hn_all@k = |Top k & HN|; hn_scope@k = |Top k & HN that pass the query's Gold scope| (fixed per query,
  same set under OFF and ON). Reported with their denominators.
- Failure record for every relevant document outside Top k: BM25 / dense document ranks inside the depth-50 lists,
  fused rank, documents ranked above it (tagged HN / other relevant / unlabeled). Category:
  NOT_IN_CANDIDATES | BM25_ONLY | DENSE_ONLY | BOTH_LISTS_RANKED_LOW.
Holdout rows are never parsed (rag_step1.gold / dev_hard_negatives). Offline: no ACL (offline_no_acl).
"""

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ai"), str(ROOT / "backend")]

CONFIG_VERSION = "gold-v2-e0-v1"
MODE, DEPTH, KS = "hybrid_doc", 50, (5, 10)
SCOPES = ("off", "on")
EXPERIMENT = "structure"
LABEL_REVIEW_PENDING = ("G004", "G016", "G018", "G026")  # STEP 1 analysis: label scope awaiting Gold author review
REFERENCE_VERSION = "gold-v2-e0-reference-v1"
REFERENCE_PATH = ROOT / "ai" / "rag_gold_v2" / "reference" / "e0-dev30.json"
REFERENCE_METRICS = tuple(f"{n}@{k}" for k in KS for n in ("hit", "recall", "mrr", "ndcg", "hn_all", "hn_scope"))


def sha256_file(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path: Path, data, overwrite=False):
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path} exists; refusing to overwrite a recorded result")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def frozen_config() -> dict:
    from rag_service.compat import COSINE_THRESHOLD_CANDIDATE, DEFAULT_PROBE_SIZE, STEP1_MODEL_TAG
    from rag_step1.embedding import PINNED_REVISION
    from rag_step1.store import EXPERIMENTS
    from rag_step2.ranking import BM25_B, BM25_K1, RRF_K
    from rag_step2 import tokenizer
    return {
        "version": CONFIG_VERSION, "gold": "Gold Set v2 (PR #99), split=dev only (30)", "experiment": EXPERIMENT,
        "corpus": {"model_tag": STEP1_MODEL_TAG, "chunker_version": EXPERIMENTS[EXPERIMENT], "reindex": False},
        "encoder": {"model": "BAAI/bge-m3", "revision": PINNED_REVISION, "device": "cuda if available else cpu",
                    "batch_size": 8, "query_embedding_only": True},
        "compat": {"policy": "rag_service.compat.check_compatibility", "threshold": COSINE_THRESHOLD_CANDIDATE,
                   "probe_size": DEFAULT_PROBE_SIZE, "on_failure": "stop, write e0-compat-failed.json, exit 2"},
        "ranking": {"mode": MODE, "depth_chunks": DEPTH, "rrf_k": RRF_K, "bm25": {"k1": BM25_K1, "b": BM25_B},
                    "tokenizer": tokenizer.VERSION, "grouping": "document version, best chunk represents it"},
        "scopes": {"off": "unrestricted", "on": "scope_from_gold(metadata_filters)"},
        "metrics": {"ks": list(KS), "per_query": ["hit", "recall", "mrr", "ndcg"], "aggregate": "mean over 30 dev",
                    "hn": ["hn_all@k", "hn_scope@k (HN passing the query's Gold scope)"]},
        "label_review_pending": list(LABEL_REVIEW_PENDING), "excluded_queries": [],
        "excluded_signals": ["approval_status", "version", "effective dates", "disclosure", "Gold labels in ranking",
                             "workbook evaluation columns", "LLM", "reranker"],
    }


def cmd_freeze(args):
    config = frozen_config()
    if args.out.exists():
        raise FileExistsError(f"{args.out} exists; a frozen config is never rewritten")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(config, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    print(digest)


class TorchEncoder:
    """QueryEncoder (rag_service.encoder protocol) over the existing rag_step1 BgeM3 on a chosen device.

    rag_service.encoder.BgeM3QueryEncoder is CPU-only by design (service runtime); this offline adapter allows CUDA.
    It does not decide compatibility: rag_service.compat.check_compatibility does.
    """

    def __init__(self, revision, device, cache_folder):
        from rag_step1.embedding import BgeM3
        self._model = BgeM3(revision, device, batch_size=8, cache_folder=cache_folder)
        self.spec = self._model.spec

    def encode_texts(self, texts):
        from rag_service.encoder import checked_vectors
        return checked_vectors(self._model.encode(list(texts)), len(texts), self.spec.dimension)

    def encode_query(self, text):
        return self.encode_texts([text])[0]


def gpu_info():
    import torch
    info = {"torch": torch.__version__, "torch_cuda": torch.version.cuda, "cuda_available": torch.cuda.is_available()}
    if info["cuda_available"]:
        p = torch.cuda.get_device_properties(0)
        info.update({"device_name": p.name, "total_memory_mib": p.total_memory // 2**20,
                     "capability": f"{p.major}.{p.minor}"})
    return info


def doc_ranks(retriever, query, mode, scope):
    out, seen = [], set()
    for position, _ in retriever.rank_chunks(query, mode, scope, DEPTH):
        key = retriever.corpus.chunks[position].document.doc_key
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def failure(doc, k, fused, bm25, dense, relevant, hn):
    in_b, in_d = doc in bm25, doc in dense
    category = ("NOT_IN_CANDIDATES" if not (in_b or in_d) else "BM25_ONLY" if not in_d else
                "DENSE_ONLY" if not in_b else "BOTH_LISTS_RANKED_LOW")
    rank = fused.index(doc) + 1 if doc in fused else None
    above = fused[:(rank - 1) if rank else len(fused)][:10]
    return {"doc": doc, "k": k, "category": category, "fused_rank": rank,
            "bm25_doc_rank": bm25.index(doc) + 1 if in_b else None,
            "dense_doc_rank": dense.index(doc) + 1 if in_d else None,
            "above_top10": [{"doc": d, "tag": "HN" if d in hn else "RELEVANT" if d in relevant else "UNLABELED"}
                            for d in above]}


def dev_hard_negatives(xlsx: Path) -> dict[str, list[str]]:
    """``hard_negative_doc_ids`` of dev rows only. For holdout rows only ``split`` is read, then the row is skipped."""
    from openpyxl import load_workbook
    book = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        rows = iter(book["Gold Set"].values)
        header = next(rows)
        ix = {name: header.index(name) for name in ("query_id", "split", "hard_negative_doc_ids")}
        out = {}
        for r in rows:
            if not any(r) or r[ix["split"]] != "dev":
                continue
            out[r[ix["query_id"]]] = sorted(p.strip() for p in str(r[ix["hard_negative_doc_ids"]] or "").split("|")
                                            if p.strip())
        return out
    finally:
        book.close()


def query_metrics(ranked, rel, hn, hn_scope, bm25, dense) -> dict:
    """Per-query metrics over a final document ranking (doc keys, unique). Shared by E0 and E1."""
    from rag_step1.metrics import score_query
    if len(set(ranked)) != len(ranked):
        raise ValueError("ranking must contain each document once")
    rel, hn, hn_scope = set(rel), set(hn), set(hn_scope)
    m = {"candidates": len(ranked), "candidate_recall": len(rel & set(ranked)) / len(rel),
         "relevant_fused_ranks": {d: (ranked.index(d) + 1 if d in ranked else None) for d in sorted(rel)}}
    for k in KS:
        sc = score_query(rel, ranked[:k], k)
        m.update({f"hit@{k}": int(sc.recall > 0), f"recall@{k}": sc.recall, f"mrr@{k}": sc.mrr,
                  f"ndcg@{k}": sc.ndcg, f"hn_all@{k}": len(set(ranked[:k]) & hn),
                  f"hn_scope@{k}": len(set(ranked[:k]) & hn_scope)})
    m["failures"] = [failure(d, k, ranked, bm25, dense, rel, hn) for k in KS for d in sorted(rel)
                     if d not in ranked[:k]]
    return m


def mean(values):
    return round(statistics.fmean(values), 4) if values else None


def cmd_run(args):
    t_start = time.perf_counter()
    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if config != json.loads(json.dumps(frozen_config(), sort_keys=True)):
        raise ValueError("code and frozen config differ")
    args.out.mkdir(parents=True, exist_ok=True)
    for name in ("e0-report.json", "e0-compat-failed.json"):
        if (args.out / name).exists():
            raise FileExistsError(f"{args.out / name} exists; refusing to overwrite")

    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_service.compat import CorpusConfig, EncoderIncompatible, check_compatibility
    from rag_step2.corpus import load_corpus
    from rag_step2.retriever import Retriever
    from rag_step2.scope import UNRESTRICTED, scope_from_gold
    import torch

    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)
    queries = list(gold.queries)
    if len(queries) != 30 or any(q.split != "dev" for q in queries):
        raise ValueError("Gold v2 dev 30 only")
    hard = dev_hard_negatives(args.gold)
    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    timing = {}

    t = time.perf_counter()
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    encoder = TorchEncoder(PINNED_REVISION, device, args.cache)
    timing["model_load_s"] = round(time.perf_counter() - t, 3)

    corpus_config = CorpusConfig(config["corpus"]["model_tag"], config["corpus"]["chunker_version"])
    t = time.perf_counter()
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], EXPERIMENT, corpus_config.model_tag)
    timing["corpus_load_s"] = round(time.perf_counter() - t, 3)

    base = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
            "gold_sha256": sha256_file(args.gold), "split": "dev", "holdout_used": False, "offline_no_acl": True,
            "db_writes": False, "reindexed": False, "device": device, "gpu": gpu_info(),
            "python": platform.python_version(), "encoder_spec": encoder.spec.__dict__,
            "running_model_tag": encoder.spec.model_tag, "stored_model_tag": corpus_config.model_tag,
            "running_tag_equals_stored": encoder.spec.model_tag == corpus_config.model_tag,
            "corpus_chunks": len(corpus.chunks), "corpus_documents": len({c.document.doc_key for c in corpus.chunks})}
    t = time.perf_counter()
    try:
        compat = check_compatibility(corpus_config, encoder, corpus, threshold=config["compat"]["threshold"],
                                     probe_size=config["compat"]["probe_size"])
    except EncoderIncompatible as exc:
        write_json(args.out / "e0-compat-failed.json", base | {"reason": exc.reason, "message": str(exc)})
        print(json.dumps({"compat": "FAILED", "reason": exc.reason, "message": str(exc)}, ensure_ascii=False))
        sys.exit(2)
    timing["compat_probe_s"] = round(time.perf_counter() - t, 3)
    compat_out = {"passed": True, "min_cosine": compat.min_cosine, "threshold": compat.threshold,
                  "probe_chunks": compat.probe_chunks, "ignored_differences": compat.ignored_differences}

    t = time.perf_counter()
    qvec, enc_ms = {}, []
    for q in queries:
        s = time.perf_counter()
        qvec[q.query] = encoder.encode_query(q.query)
        enc_ms.append((time.perf_counter() - s) * 1000)
    if device == "cuda":
        torch.cuda.synchronize()
    timing["query_encode_total_s"] = round(time.perf_counter() - t, 3)
    timing["query_encode_ms"] = {"p50": round(statistics.median(enc_ms), 2), "max": round(max(enc_ms), 2)}
    retriever = Retriever(corpus, lambda s: qvec[s])
    docs = {}
    for ch in corpus.chunks:
        docs.setdefault(ch.document.doc_key, ch.document)

    per_query, retr_ms = {}, {s: [] for s in SCOPES}
    for q in queries:
        gscope, not_applied = scope_from_gold(q.metadata_filters)
        rel = set(q.relevant_documents)
        hn = set(hard[q.query_id])
        hn_scope = {h for h in hn if gscope.allows(docs[h])}
        entry = {"query": q.query, "query_type": q.query_type, "relevant": sorted(rel), "hard_negatives": sorted(hn),
                 "hard_negatives_scope_pass": sorted(hn_scope), "gold_scope": gscope.as_dict(),
                 "scope_keys_not_applied": list(not_applied), "label_review_pending": q.query_id in LABEL_REVIEW_PENDING}
        for s in SCOPES:
            scope = UNRESTRICTED if s == "off" else gscope
            started = time.perf_counter()
            fused = doc_ranks(retriever, q.query, MODE, scope)
            retr_ms[s].append((time.perf_counter() - started) * 1000)
            top5 = [h.doc_key for h in retriever.search(q.query, MODE, scope, 5, DEPTH)]
            if fused[:5] != top5:
                raise AssertionError(f"{q.query_id}/{s}: Top 5 differs from Retriever.search")
            bm25 = doc_ranks(retriever, q.query, "bm25", scope)
            dense = doc_ranks(retriever, q.query, "dense", scope)
            m = {"top10": [{"doc": d, "tag": "RELEVANT" if d in rel else "HN" if d in hn else "",
                            "title": docs[d].title} for d in fused[:10]]}
            m.update(query_metrics(fused, rel, hn, hn_scope, bm25, dense))
            entry[s] = m
        per_query[q.query_id] = entry
    ids = list(per_query)
    names = [f"{n}@{k}" for k in KS for n in ("hit", "recall", "mrr", "ndcg")]
    summary = {}
    for s in SCOPES:
        rows = [per_query[i][s] for i in ids]
        summ = {n: mean([r[n] for r in rows]) for n in names}
        summ["candidate_recall"] = mean([r["candidate_recall"] for r in rows])
        for k in KS:
            summ[f"hn_all@{k}_total"] = sum(r[f"hn_all@{k}"] for r in rows)
            summ[f"hn_scope@{k}_total"] = sum(r[f"hn_scope@{k}"] for r in rows)
            summ[f"queries_with_hn_all@{k}"] = sum(r[f"hn_all@{k}"] > 0 for r in rows)
        summ["failure_categories@5"] = dict(Counter(f["category"] for r in rows for f in r["failures"] if f["k"] == 5))
        summ["failure_categories@10"] = dict(Counter(f["category"] for r in rows for f in r["failures"] if f["k"] == 10))
        summ["by_query_type"] = {t: {n: mean([per_query[i][s][n] for i in ids if per_query[i]["query_type"] == t])
                                     for n in ("hit@5", "recall@5", "mrr@5", "recall@10", "mrr@10")} |
                                 {"n": sum(per_query[i]["query_type"] == t for i in ids)}
                                 for t in sorted({per_query[i]["query_type"] for i in ids})}
        summ["retrieval_ms"] = {"p50": round(statistics.median(retr_ms[s]), 2),
                                "p95": round(sorted(retr_ms[s])[max(0, round(.95 * len(ids)) - 1)], 2),
                                "max": round(max(retr_ms[s]), 2)}
        summary[s] = summ
    summary["hn_denominators"] = {"hn_all": sum(len(per_query[i]["hard_negatives"]) for i in ids),
                                  "hn_scope_pass": sum(len(per_query[i]["hard_negatives_scope_pass"]) for i in ids)}
    summary["scope_on_minus_off"] = {n: round(summary["on"][n] - summary["off"][n], 4) for n in names}
    summary["per_query_change_on_vs_off"] = {
        n: {"improved": [i for i in ids if per_query[i]["on"][n] > per_query[i]["off"][n] + 1e-12],
            "worsened": [i for i in ids if per_query[i]["on"][n] < per_query[i]["off"][n] - 1e-12]}
        for n in ("recall@5", "mrr@5", "recall@10", "mrr@10")}
    if device == "cuda":
        timing["peak_cuda_allocated_mib"] = round(torch.cuda.max_memory_allocated() / 2**20, 1)
    timing["total_s"] = round(time.perf_counter() - t_start, 3)
    report = base | {"compat": compat_out, "timing": timing, "summary": summary,
                     "label_review_pending": list(LABEL_REVIEW_PENDING), "per_query": per_query}
    write_json(args.out / "e0-report.json", report)
    print(json.dumps({"compat_min_cosine": compat.min_cosine, "running_tag_equals_stored":
                      base["running_tag_equals_stored"], "timing": timing,
                      **{s: {k: v for k, v in summary[s].items() if k not in ("by_query_type",)} for s in SCOPES},
                      "hn_denominators": summary["hn_denominators"]}, ensure_ascii=False, indent=1))


def cmd_gpu_check(args):
    """Load-only check: BGE-M3 on CUDA with one dummy query. No Gold, no DB, no ranking."""
    import torch
    from rag_step1.embedding import PINNED_REVISION
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "gpu": gpu_info()}
    if not out["gpu"]["cuda_available"]:
        raise SystemExit("CUDA not available")
    torch.cuda.reset_peak_memory_stats()
    t = time.perf_counter()
    enc = TorchEncoder(PINNED_REVISION, "cuda", args.cache)
    v = enc.encode_query("CHG-2507 변경 승인 기록")
    out["bge_m3"] = {"device": str(next(enc._model.model.parameters()).device), "spec_device": enc.spec.device,
                     "model_tag": enc.spec.model_tag, "dim": int(v.shape[0]), "load_s": round(time.perf_counter() - t, 3),
                     "peak_cuda_allocated_mib": round(torch.cuda.max_memory_allocated() / 2**20, 1)}
    write_json(args.out / "gpu-check.json", out)
    print(json.dumps(out, ensure_ascii=False, indent=1))


def build_reference(report: dict) -> dict:
    """Shareable E0 reference: identifiers, per-query Top 10 doc IDs and metrics only.

    No query text, titles, timings, paths, hosts or credentials. An E0 report is dev-only, so holdout
    content can never be in it (checked)."""
    if report.get("split") != "dev" or report.get("holdout_used") is not False or len(report["per_query"]) != 30:
        raise ValueError("E0 reference must come from a dev-only 30-query report")
    keys = ("hit@5", "recall@5", "mrr@5", "ndcg@5", "hit@10", "recall@10", "mrr@10", "ndcg@10", "candidate_recall")
    spec = report["encoder_spec"]
    return {
        "version": REFERENCE_VERSION, "config_version": CONFIG_VERSION, "config_sha256": report["config_sha256"],
        "gold_sha256": report["gold_sha256"], "split": "dev", "queries": len(report["per_query"]),
        "holdout_used": False, "offline_no_acl": True,
        "corpus": {"model_tag": report["stored_model_tag"], "chunks": report["corpus_chunks"],
                   "documents": report["corpus_documents"]},
        "measured_with": {"date": report["generated_at"][:10], "device": report["device"],
                          "torch": spec["torch_version"], "transformers": spec["transformers_version"],
                          "sentence_transformers": spec["sentence_transformers_version"],
                          "running_tag_equals_stored": report["running_tag_equals_stored"],
                          "compat_min_cosine": report["compat"]["min_cosine"]},
        "summary": {s: {k: report["summary"][s][k] for k in keys} |
                    {f"{h}@{k}_total": report["summary"][s][f"{h}@{k}_total"] for h in ("hn_all", "hn_scope") for k in KS}
                    for s in SCOPES},
        "hn_denominators": report["summary"]["hn_denominators"],
        "label_review_pending": list(LABEL_REVIEW_PENDING),
        "per_query": {qid: {"label_review_pending": q["label_review_pending"],
                            **{s: {"top10": [t["doc"] for t in q[s]["top10"]],
                                   **{m: q[s][m] for m in REFERENCE_METRICS}} for s in SCOPES}}
                      for qid, q in sorted(report["per_query"].items())},
    }


def compare_to_reference(report: dict, reference: dict, tol: float = 1e-9) -> list[str]:
    """Differences between a new E0 report and the reference ([] = reproduced)."""
    diffs = []
    for key, got, want in (("config_sha256", report["config_sha256"], reference["config_sha256"]),
                           ("gold_sha256", report["gold_sha256"], reference["gold_sha256"]),
                           ("corpus.model_tag", report["stored_model_tag"], reference["corpus"]["model_tag"])):
        if got != want:
            diffs.append(f"{key}: {got} != reference {want}")
    if set(report["per_query"]) != set(reference["per_query"]):
        return diffs + ["query ids differ"]
    for qid, ref in sorted(reference["per_query"].items()):
        for s in SCOPES:
            new = report["per_query"][qid][s]
            top = [t["doc"] for t in new["top10"]]
            if top != ref[s]["top10"]:
                diffs.append(f"{qid}/{s} top10: {top} != reference {ref[s]['top10']}")
            for m in REFERENCE_METRICS:
                if abs(new[m] - ref[s][m]) > tol:
                    diffs.append(f"{qid}/{s} {m}: {new[m]} != reference {ref[s][m]}")
    return diffs


def cmd_reference(args):
    ref = build_reference(json.loads(args.report.read_text(encoding="utf-8")))
    if args.out.exists():
        raise FileExistsError(f"{args.out} exists; refusing to overwrite the reference")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(ref, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(sha256_file(args.out))


def cmd_verify(args):
    report = json.loads(args.report.read_text(encoding="utf-8"))
    diffs = compare_to_reference(report, json.loads(args.reference.read_text(encoding="utf-8")))
    print(json.dumps({"reproduced": not diffs, "count": len(diffs), "differences": diffs[:50]},
                     ensure_ascii=False, indent=1))
    sys.exit(0 if not diffs else 1)


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=Path("storage/rag/gold-v2/e0/config.json"))
    r = sub.add_parser("run")
    r.add_argument("--config", type=Path, default=Path("storage/rag/gold-v2/e0/config.json"))
    r.add_argument("--sha256", required=True)
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--gold", type=Path, required=True)
    r.add_argument("--cache", required=True)
    r.add_argument("--device", choices=("cpu", "cuda"))
    r.add_argument("--out", type=Path, default=Path("storage/rag/gold-v2/e0"))
    g = sub.add_parser("gpu-check")
    g.add_argument("--cache", required=True)
    g.add_argument("--out", type=Path, default=Path("storage/rag/gold-v2/e0"))
    v = sub.add_parser("verify")
    v.add_argument("--report", type=Path, default=Path("storage/rag/gold-v2/e0/e0-report.json"))
    v.add_argument("--reference", type=Path, default=REFERENCE_PATH)
    x = sub.add_parser("reference")
    x.add_argument("--report", type=Path, required=True)
    x.add_argument("--out", type=Path, default=REFERENCE_PATH)
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run, "gpu-check": cmd_gpu_check, "verify": cmd_verify,
     "reference": cmd_reference}[args.cmd](args)


if __name__ == "__main__":
    main()
