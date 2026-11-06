"""Run from repo root: PYTHONPATH=ai;backend python -m rag_e4 --help.

Offline E4 on Gold dev only. Reads the Structure experiment DB read-only. E4-b vectors are computed
in memory with the pinned BGE-M3 and cached under a separate local path (never written to the DB).
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def build_parser() -> argparse.ArgumentParser:
    from rag_step1.embedding import PINNED_REVISION
    parser = argparse.ArgumentParser(description="Offline E4 metadata contextual indexing on Gold dev")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--pdf-dir", type=Path, default=Path("backend/dummy_data"))
    parser.add_argument("--out", type=Path, default=Path("storage/rag/e4"))
    parser.add_argument("--vector-cache", type=Path, default=Path("storage/rag/e4/cache"))
    parser.add_argument("--revision", default=PINNED_REVISION)
    parser.add_argument("--device", choices=("cpu", "cuda"))
    parser.add_argument("--cache", default="hf_cache")
    return parser


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _digest(lines) -> str:
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()


def embed_with_cache(embedder, texts: list[str], cache_dir: Path, tag: str) -> tuple[np.ndarray, dict]:
    """Encode enriched chunk texts once; cache by (model tag, header version, texts) under a local path."""
    import torch
    key = hashlib.sha256(json.dumps([embedder.spec.model_tag, tag, texts], ensure_ascii=False).encode()).hexdigest()[:24]
    vec_path, meta_path = cache_dir / f"{key}.npy", cache_dir / f"{key}.json"
    if vec_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return np.load(vec_path), {**meta, "loaded_from_cache": True}
    cuda = torch.cuda.is_available() and embedder.spec.device == "cuda"
    if cuda:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    started = time.perf_counter()
    vectors = embedder.encode(texts)  # same validation as STEP 1: no silent truncation, 1024-d, finite
    if cuda:
        torch.cuda.synchronize()
    meta = {"cache_key": key, "chunks": len(texts), "reembedding_seconds": round(time.perf_counter() - started, 4),
            "peak_cuda_allocated_bytes": torch.cuda.max_memory_allocated() if cuda else None,
            "device": embedder.spec.device, "batch_size": embedder.spec.batch_size}
    cache_dir.mkdir(parents=True, exist_ok=True)
    np.save(vec_path, vectors)
    meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return vectors, {**meta, "loaded_from_cache": False}


def main(argv=None):
    args = build_parser().parse_args(argv)
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3
    from rag_step1.gold import load_dev_gold
    from rag_step1.pipeline import Profile, write_report
    from rag_step2.corpus import load_corpus
    from rag_e4.enrichment import HEADER_VERSION, build_header, enriched_texts
    from rag_e4.experiment import build_retrievers, latency_summary, run_e4

    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)  # dev only; holdout rows counted, never parsed
    with Profile() as model_profile:
        embedder = BgeM3(args.revision, args.device, cache_folder=args.cache)
    query_vectors, encode_ms = {}, []
    for q in gold.queries:
        started = time.perf_counter()
        query_vectors[q.query] = embedder.encode([q.query])[0]
        encode_ms.append((time.perf_counter() - started) * 1000)

    def encode(query: str):
        if query not in query_vectors:
            raise KeyError("Only precomputed dev query embeddings are allowed in offline runs")
        return query_vectors[query]

    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", embedder.spec.model_tag)
    started = time.perf_counter()
    texts = enriched_texts(corpus)
    header_seconds = round(time.perf_counter() - started, 4)
    vectors, embed_meta = embed_with_cache(embedder, texts, args.vector_cache, HEADER_VERSION)
    retrievers, bm25_build = build_retrievers(corpus, encode, texts, vectors)
    report = run_e4(retrievers, gold.queries)

    pdfs = sorted(args.pdf_dir.glob("DOC-*.pdf"))
    pdf_lines = [f"{p.name.split('_', 1)[0]} {_sha256(p)}" for p in pdfs]
    db_lines = [f"{d.doc_key} {d.ref.sha256}" for d in {c.document for c in corpus.chunks}]
    sample = corpus.chunks[0].document
    report.update({
        "experiment": "E4", "split": "dev", "holdout_used": False, "e2e_scenarios_used": False,
        "offline_no_acl": True,
        "acl_note": "Search ACL allowed-scope format is TBD (contracts §5-A/§9); no ACL applied. Not an ACL verification.",
        "corpus": {"experiment": corpus.experiment, "chunker_version": corpus.chunker_version,
                   "embedding_model": corpus.model_tag, "chunks": len(corpus.chunks),
                   "documents": len(db_lines)},
        "hashes": {"gold_xlsx_sha256": _sha256(args.gold), "pdf_files_set_sha256": _digest(pdf_lines),
                   "db_documents_set_sha256": _digest(db_lines),
                   "pdf_files_equal_db": sorted(pdf_lines) == sorted(db_lines)},
        "header": {"version": HEADER_VERSION, "example": build_header(sample),
                   "fields": ["document_number", "title", "document_type", "evidence_type_code + EVIDENCE_TYPES label",
                              "product_code", "lot_code", "change_number"],
                   "excluded": ["approval_status", "disclosure_class", "effective dates", "raw_metadata", "doc_key",
                                "Gold labels", "hand-written aliases"]},
        "costs": {"header_build_seconds": header_seconds, "bm25_index_build_seconds": bm25_build,
                  "e4b_reembedding": embed_meta,
                  "e4a_reembedding": "none (stored embeddings reused)"},
        "run": {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "git_head": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
                "model_load_profile": model_profile.result(), "query_encoding_latency": latency_summary(encode_ms),
                "device": embedder.spec.device},
    })
    path = args.out / "e4-structure.json"
    write_report(path, report)
    print(json.dumps({arm: {k: report["conditions"][arm]["metrics"][k] for k in ("Recall@5", "MRR@5", "nDCG@5")}
                      | {"p50_ms": report["conditions"][arm]["retrieval_latency"]["p50_ms"],
                         "p95_ms": report["conditions"][arm]["retrieval_latency"]["p95_ms"]}
                      for arm in report["conditions"]} | {"costs": report["costs"], "hashes": report["hashes"]},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
