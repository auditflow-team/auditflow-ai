"""X2 stage 2 (CPU .venv or separate GPU venv): score frozen (query, chunk) pairs with the pinned cross-encoder.

Reads ONLY the frozen candidate file (hash-checked); no DB, no Gold, no labels.
  python ai/rag_rerank/score_pairs.py --candidates storage/rag/rerank/candidates.json --sha256 <hex> \
      --device cuda --batch-size 16 --queries G001 G002 --arms A B --out storage/rag/rerank/probe-gpu.json
float32 only (float16 needs separate approval). TF32 is disabled and recorded.
"""

import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rag_rerank.common import (ARMS, DEFAULT_BATCH_SIZE, MAX_LENGTH, RERANKER_ID, RERANKER_REVISION,  # noqa: E402
                               arm_chunks, load_candidates)


class RssPeak:
    def __enter__(self):
        import psutil
        self.p = psutil.Process()
        self.peak = self.p.memory_info().rss
        self.stop = threading.Event()
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()
        return self

    def _run(self):
        while not self.stop.wait(.05):
            self.peak = max(self.peak, self.p.memory_info().rss)

    def __exit__(self, *a):
        self.stop.set()
        self.t.join()


def latency(values):
    o = sorted(values)
    return {"n": len(o), "p50_s": round(statistics.median(o), 4),
            "p95_s": round(o[min(len(o) - 1, max(0, round(.95 * len(o)) - 1))], 4), "max_s": round(o[-1], 4)}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--candidates", type=Path, required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--device", choices=("cpu", "cuda"), required=True)
    p.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE, choices=(8, 16))
    p.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    p.add_argument("--queries", nargs="+", help="query IDs; default all in the candidate file")
    p.add_argument("--cache", default="storage/hf_cache")
    p.add_argument("--dedupe-text", action="store_true",
                   help="option b: score byte-identical index_text once per query and reuse the score")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)

    import torch
    from sentence_transformers import CrossEncoder

    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    torch.set_float32_matmul_precision("highest")

    data = load_candidates(args.candidates, args.sha256)
    entries = [e for e in data["queries"] if not args.queries or e["query_id"] in args.queries]
    if args.queries and {e["query_id"] for e in entries} != set(args.queries):
        raise ValueError("Unknown query IDs")
    chunks = data["chunks"]
    cuda = args.device == "cuda"
    if cuda and not torch.cuda.is_available():
        raise RuntimeError("CUDA not available in this environment")

    def sync():
        if cuda:
            torch.cuda.synchronize()

    with RssPeak() as rss:
        if cuda:
            torch.cuda.reset_peak_memory_stats()
        started = time.perf_counter()
        ce = CrossEncoder(RERANKER_ID, revision=RERANKER_REVISION, cache_folder=args.cache, device=args.device,
                          max_length=MAX_LENGTH)
        ce.model.float()
        sync()
        load_s = time.perf_counter() - started
        mem_after_load = ({"allocated": torch.cuda.memory_allocated(), "reserved": torch.cuda.memory_reserved()}
                          if cuda else None)
        # Warm-up on a fixed non-dev string (kernel/allocator init excluded from per-query latency).
        started = time.perf_counter()
        ce.predict([("warm-up", "warm-up")], batch_size=1, show_progress_bar=False)
        sync()
        warmup_s = time.perf_counter() - started

        out_scores, timings, vram = {}, {}, {}
        for arm in args.arms:
            if cuda:
                torch.cuda.reset_peak_memory_stats()
            out_scores[arm], times = {}, []
            for e in entries:
                positions = sorted({pos for _, pos in arm_chunks(e, arm)})
                if args.dedupe_text:
                    # Option b (approved): byte-identical index_text is scored once per query; the score is
                    # reused for every candidate chunk with that text. No candidate is removed.
                    unique = list(dict.fromkeys(chunks[str(pos)]["index_text"] for pos in positions))
                else:
                    unique = [chunks[str(pos)]["index_text"] for pos in positions]
                pairs = [(e["query"], t) for t in unique]
                sync()
                started = time.perf_counter()
                s = ce.predict(pairs, batch_size=args.batch_size, show_progress_bar=False, convert_to_numpy=True)
                sync()
                times.append({"query_id": e["query_id"], "chunks": len(positions), "pairs": len(pairs),
                              "seconds": round(time.perf_counter() - started, 4)})
                if args.dedupe_text:
                    by_text = dict(zip(unique, (float(v) for v in s)))
                    out_scores[arm][e["query_id"]] = {str(pos): by_text[chunks[str(pos)]["index_text"]]
                                                      for pos in positions}
                else:
                    out_scores[arm][e["query_id"]] = {str(pos): float(v) for pos, v in zip(positions, s)}
            timings[arm] = {"per_query": times, **latency([t["seconds"] for t in times])}
            if cuda:
                vram[arm] = {"max_allocated": torch.cuda.max_memory_allocated(),
                             "max_reserved": torch.cuda.max_memory_reserved()}

    env = {"device": args.device, "dtype": str(next(ce.model.parameters()).dtype), "batch_size": args.batch_size,
           "dedupe_text": args.dedupe_text,
           "max_length": MAX_LENGTH, "activation": str(getattr(ce, "activation_fn", None)),
           "attn_implementation": getattr(getattr(ce.model, "config", None), "_attn_implementation", None),
           "tf32": {"matmul.allow_tf32": torch.backends.cuda.matmul.allow_tf32,
                    "cudnn.allow_tf32": torch.backends.cudnn.allow_tf32,
                    "float32_matmul_precision": torch.get_float32_matmul_precision()},
           "torch_threads": torch.get_num_threads(), "python": platform.python_version(),
           "executable": sys.executable,
           **{f"{n}_version": importlib.metadata.version(n)
              for n in ("torch", "sentence-transformers", "transformers", "tokenizers")},
           "torch_cuda": torch.version.cuda, "hf_offline": os.environ.get("HF_HUB_OFFLINE")}
    if cuda:
        free, total = torch.cuda.mem_get_info()
        env.update({"gpu": torch.cuda.get_device_name(0), "capability": list(torch.cuda.get_device_capability(0)),
                    "cudnn": torch.backends.cudnn.version(), "gpu_total_bytes": total, "gpu_free_bytes_end": free})
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "candidates_sha256": args.sha256, "reranker": {"model": RERANKER_ID, "revision": RERANKER_REVISION},
              "environment": env, "queries": [e["query_id"] for e in entries],
              "load_seconds": round(load_s, 3), "warmup_seconds": round(warmup_s, 3),
              "memory": {"peak_rss_bytes": rss.peak, "cuda_after_load": mem_after_load, "cuda_per_arm": vram},
              "timings": timings, "scores": out_scores}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("environment", "load_seconds", "warmup_seconds", "memory")} |
                     {"timings": {a: {k: v for k, v in t.items() if k != "per_query"} for a, t in timings.items()}},
                     indent=1, default=str))


if __name__ == "__main__":
    main()
