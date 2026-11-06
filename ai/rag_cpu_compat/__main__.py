"""STEP 1 (runtime prep): BGE-M3 CPU compatibility and performance. Offline, read-only.

Run from the worktree root (PYTHONPATH=ai;backend):
    python -m rag_cpu_compat run --device cpu  --env-file <.env.rag-local> --gold <xlsx> --out storage/rag/cpu-compat/cpu
    python -m rag_cpu_compat run --device cuda ... --out storage/rag/cpu-compat/gpu   (same code, GPU venv)
    python -m rag_cpu_compat compare --cpu storage/rag/cpu-compat/cpu --gpu storage/rag/cpu-compat/gpu

- Experiment DBs are read through rag_step2.corpus.load_corpus (default_transaction_read_only=on, isolated-DB name
  check). Nothing is written to any DB. Stored embeddings are never regenerated in place or overwritten.
- The corpus is loaded with the STORED tag (built on CUDA), not with the running encoder's tag, which is exactly
  the compatibility question being measured.
- Only Gold dev queries are used (rag_step1.gold.load_dev_gold; holdout rows are counted, never parsed).
"""

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

# Tag stored with the STEP 1 corpora (both experiment DBs). Never recomputed or rewritten here.
STORED_TAG = "BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181:a294c9f1611c0820"
# EmbeddingSpec fields of the STEP 1 indexing run that are environment-specific (STEP 1 run report, embedding_spec).
# Replacing only these in the running spec must reproduce STORED_TAG; that proves the tag mismatch has no other cause.
STORED_ENVIRONMENT_FIELDS = {"device": "cuda", "torch_version": "2.11.0+cu128"}
# Candidate (not adopted) cosine threshold for the next STEP's encoder/stored-vector compatibility probe.
COMPAT_COSINE_CANDIDATE = 0.9999
HEADLINE = ("hybrid_doc", 50, "on")  # current provisional default: Structure + hybrid_doc, N=50, Scope ON


def _pct(values, p):
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, int(np.ceil(p / 100 * len(ordered))) - 1))]  # nearest-rank


def _stats(values) -> dict:
    return {"n": len(values), "min": float(min(values)), "p1": float(_pct(values, 1)), "p5": float(_pct(values, 5)),
            "p50": float(_pct(values, 50)), "mean": float(statistics.fmean(values)), "max": float(max(values))}


def _latency(ms) -> dict:
    return {"n": len(ms), "p50_ms": round(_pct(ms, 50), 2), "p95_ms": round(_pct(ms, 95), 2),
            "max_ms": round(max(ms), 2), "mean_ms": round(statistics.fmean(ms), 2)}


def _git_head():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def run(args) -> None:
    import psutil
    import torch
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, EmbeddingSpec
    from rag_step1.gold import load_dev_gold
    from rag_step1.pipeline import Profile
    from rag_step2.corpus import load_corpus
    from rag_step2.experiments import run_e1, run_e2
    from rag_step2.retriever import Retriever

    if args.threads:
        torch.set_num_threads(args.threads)
    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)
    out: Path = args.out

    with Profile() as load_profile:
        embedder = BgeM3(args.revision, args.device, cache_folder=args.cache)
    spec = embedder.spec

    # Query embedding latency: one query per call (as the search API would), several rounds after the init probe.
    vectors, per_round = {}, []
    for _ in range(args.rounds):
        ms = []
        for q in gold.queries:
            started = time.perf_counter()
            v = embedder.encode([q.query])[0]
            if args.device == "cuda":
                torch.cuda.synchronize()
            ms.append((time.perf_counter() - started) * 1000)
            vectors.setdefault(q.query_id, v)
        per_round.append(ms)
    ids = [q.query_id for q in gold.queries]
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "query_vectors.npy", np.stack([vectors[i] for i in ids]))
    _write(out / "query_ids.json", ids)

    by_text = {q.query: vectors[q.query_id] for q in gold.queries}

    def encode(query: str):
        if query not in by_text:
            raise KeyError("Only precomputed dev query embeddings are allowed")
        return by_text[query]

    stored_like = EmbeddingSpec(**(asdict(spec) | STORED_ENVIRONMENT_FIELDS))
    info = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_head": _git_head(),
        "python": platform.python_version(), "platform": platform.platform(), "processor": platform.processor(),
        "logical_cpus": psutil.cpu_count(), "physical_cpus": psutil.cpu_count(logical=False),
        "torch_threads": torch.get_num_threads(), "cuda_available": torch.cuda.is_available(),
        "cuda_device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "embedding_spec": asdict(spec), "running_model_tag": spec.model_tag, "stored_tag": STORED_TAG,
        "running_tag_equals_stored": spec.model_tag == STORED_TAG,
        "stored_tag_reproduced_from_cuda_fields": stored_like.model_tag == STORED_TAG,
        "model_load_profile": load_profile.result(),
        "query_latency_all_rounds": _latency([m for r in per_round for m in r]),
        "query_latency_by_round": [_latency(r) for r in per_round],
        "dev_queries": len(ids), "gold_split_counts": gold.split_counts,
    }

    corpora = {e: load_corpus(os.environ[f"RAG_{e.upper()}_DATABASE_URL"], e, STORED_TAG) for e in args.experiment}
    for e, corpus in corpora.items():
        info[f"{e}_corpus"] = {"chunks": len(corpus.chunks), "documents": len({c.document.doc_key for c in corpus.chunks})}
        retriever = Retriever(corpus, encode)
        _write(out / f"e1-{e}.json", run_e1(retriever, gold.queries))
        _write(out / f"e2-{e}.json", run_e2(retriever, gold.queries))

    if args.reembed:
        # Re-embed the stored index_text in memory (never written back) and compare with the stored vectors.
        corpus = corpora[args.reembed]
        texts = [c.index_text for c in corpus.chunks]
        with Profile() as reembed_profile:
            fresh = embedder.encode(texts)
        cos = np.einsum("ij,ij->i", fresh, corpus.vectors).astype(float).tolist()  # both L2-normalized
        worst = sorted(range(len(cos)), key=cos.__getitem__)[:5]
        info["reembed"] = {
            "experiment": args.reembed, "chunks": len(texts), "profile": reembed_profile.result(),
            "chunks_per_second": round(len(texts) / reembed_profile.seconds, 2),
            "cosine_fresh_vs_stored": _stats(cos),
            "candidate_threshold": COMPAT_COSINE_CANDIDATE,
            "below_candidate_threshold": sum(c < COMPAT_COSINE_CANDIDATE for c in cos),
            "below_0_999": sum(c < .999 for c in cos),
            "worst": [{"doc_key": corpus.chunks[i].document.doc_key, "chunk_index": corpus.chunks[i].chunk_index,
                       "cosine": cos[i], "index_text_chars": len(texts[i])} for i in worst],
        }
        # "What if the corpus were re-indexed on this device": same queries, fresh chunk vectors (in memory only).
        _write(out / f"e2-{args.reembed}-reembedded.json",
               run_e2(Retriever(corpus, encode, vectors=fresh), gold.queries))
    _write(out / "run.json", info)
    print(json.dumps({k: info[k] for k in ("running_model_tag", "running_tag_equals_stored",
                                           "stored_tag_reproduced_from_cuda_fields", "model_load_profile",
                                           "query_latency_all_rounds")} | {"reembed": info.get("reembed", {}).get(
                                               "cosine_fresh_vs_stored")}, ensure_ascii=False, indent=1))


def _conditions(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {(c["mode"], c["depth"], c["scope"]): c for c in data["conditions"]}


def _metrics(condition) -> dict:
    return {m: condition["metrics"][m] for m in ("Recall@5", "MRR@5", "nDCG@5")}


def _same_top5(a, b) -> str:
    """Count queries whose returned Top 5 doc_key lists are identical (query ids must line up)."""
    qa, qb = a["queries"], b["queries"]
    if [q["query_id"] for q in qa] != [q["query_id"] for q in qb]:
        raise ValueError("Query order differs between the two reports")
    return f"{sum(x['returned'] == y['returned'] for x, y in zip(qa, qb))}/{len(qa)}"


def compare(args) -> None:
    cpu_ids = json.loads((args.cpu / "query_ids.json").read_text(encoding="utf-8"))
    gpu_ids = json.loads((args.gpu / "query_ids.json").read_text(encoding="utf-8"))
    if cpu_ids != gpu_ids:
        raise ValueError("Query sets differ")
    qc, qg = np.load(args.cpu / "query_vectors.npy"), np.load(args.gpu / "query_vectors.npy")
    result = {"query_vector_cosine_cpu_vs_gpu": _stats(np.einsum("ij,ij->i", qc, qg).astype(float).tolist())}
    for name in sorted(p.name for p in args.cpu.glob("e[12]-*.json") if "reembedded" not in p.name):
        if not (args.gpu / name).exists():
            continue
        c, g = _conditions(args.cpu / name), _conditions(args.gpu / name)
        result[name] = [{"mode": k[0], "depth": k[1], "scope": k[2], "cpu": _metrics(c[k]), "gpu": _metrics(g[k]),
                         "identical_top5_queries": _same_top5(c[k], g[k])} for k in sorted(c)]
        if name.startswith("e2-") and HEADLINE in c:
            result[f"headline {name}"] = {"condition": HEADLINE, "cpu": _metrics(c[HEADLINE]),
                                          "gpu": _metrics(g[HEADLINE]),
                                          "identical_top5_queries": _same_top5(c[HEADLINE], g[HEADLINE])}
    for path in sorted(args.cpu.glob("e2-*-reembedded.json")):
        # CPU queries on CPU-re-embedded chunks (in memory) vs CPU queries on the stored GPU chunks
        base = args.cpu / path.name.replace("-reembedded", "")
        c, s = _conditions(path), _conditions(base)
        result[f"{path.name} vs {base.name}"] = [
            {"mode": k[0], "depth": k[1], "scope": k[2], "reembedded": _metrics(c[k]), "stored": _metrics(s[k]),
             "identical_top5_queries": _same_top5(c[k], s[k])} for k in sorted(c)]
    _write(args.out, result)
    print(json.dumps(result, ensure_ascii=False, indent=1))


def main(argv=None) -> None:
    from rag_step1.embedding import PINNED_REVISION
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--device", choices=("cpu", "cuda"), required=True)
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--gold", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--cache", default="hf_cache")
    r.add_argument("--revision", default=PINNED_REVISION)
    r.add_argument("--experiment", nargs="+", choices=("structure", "fixed"), default=["structure", "fixed"])
    r.add_argument("--rounds", type=int, default=3)
    r.add_argument("--threads", type=int)
    r.add_argument("--reembed", choices=("structure", "fixed"))
    c = sub.add_parser("compare")
    c.add_argument("--cpu", type=Path, required=True)
    c.add_argument("--gpu", type=Path, required=True)
    c.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    (run if args.command == "run" else compare)(args)


if __name__ == "__main__":
    main()
