"""Run from repo root: PYTHONPATH=ai;backend python -m rag_step2 --help.

Offline only: reads the STEP 1 experiment DBs read-only, evaluates Gold dev, writes JSON reports.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def build_parser() -> argparse.ArgumentParser:
    from rag_step1.embedding import PINNED_REVISION
    from rag_step2.experiments import DEFAULT_DEPTH, SENSITIVITY_DEPTHS
    parser = argparse.ArgumentParser(description="Offline STEP 2 E1/E2 on Gold dev; holdout and ACL-free API are disabled")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--experiment", nargs="+", choices=("structure", "fixed"), default=["structure", "fixed"])
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("storage/rag/step2"))
    parser.add_argument("--revision", default=PINNED_REVISION)
    parser.add_argument("--device", choices=("cpu", "cuda"))
    parser.add_argument("--cache", default="hf_cache")
    parser.add_argument("--depths", type=int, nargs="+", default=list(SENSITIVITY_DEPTHS))
    parser.add_argument("--e2-depth", type=int, default=DEFAULT_DEPTH)
    return parser


def _git_head() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def main(argv=None):
    args = build_parser().parse_args(argv)
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3
    from rag_step1.gold import load_dev_gold
    from rag_step1.pipeline import Profile, write_report
    from rag_step2.corpus import load_corpus
    from rag_step2.experiments import _latency, run_e1, run_e2
    from rag_step2.retriever import Retriever

    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)  # dev only; holdout rows are counted, never parsed
    with Profile() as model_profile:
        embedder = BgeM3(args.revision, args.device, cache_folder=args.cache)
    query_vectors, encode_ms = {}, []
    for q in gold.queries:
        started = time.perf_counter()
        query_vectors[q.query] = embedder.encode([q.query])[0]
        encode_ms.append((time.perf_counter() - started) * 1000)
    run_info = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_head": _git_head(),
                "embedding_spec_device": embedder.spec.device, "model_load_profile": model_profile.result(),
                "query_encoding_latency": _latency(encode_ms), "dev_queries": len(gold.queries),
                "gold_split_counts": gold.split_counts}

    def encode(query: str):
        if query not in query_vectors:
            raise KeyError("Only precomputed dev query embeddings are allowed in offline runs")
        return query_vectors[query]

    summary = {}
    for experiment in args.experiment:
        url = os.environ[f"RAG_{experiment.upper()}_DATABASE_URL"]
        corpus = load_corpus(url, experiment, embedder.spec.model_tag)
        retriever = Retriever(corpus, encode)
        for name, report in (("e1", run_e1(retriever, gold.queries, args.depths)),
                             ("e2", run_e2(retriever, gold.queries, args.e2_depth))):
            report["run"] = run_info
            path = args.out / f"{name}-{experiment}.json"
            write_report(path, report)
            summary[f"{name}-{experiment}"] = [
                {k: c[k] for k in ("mode", "depth", "scope")} |
                {m: c["metrics"][m] for m in ("Recall@5", "MRR@5", "nDCG@5")} |
                {"p50_ms": c["retrieval_latency"]["p50_ms"]} for c in report["conditions"]]
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
