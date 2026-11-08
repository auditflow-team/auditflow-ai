"""X2 stage 1 (existing CPU .venv): reproduce baseline candidates and freeze them to a file with SHA-256.

Usage (repo root):
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python ai/rag_rerank/export_candidates.py --env-file .env.rag-local \
      --gold <xlsx> --cache storage/hf_cache --out storage/rag/rerank/candidates.json

Reads the Structure experiment DB read-only. Gold labels are NOT written to the file (labels_included=false);
only dev query IDs/text and Gold metadata_filters-derived scope (as the baseline uses) are stored.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ai"), str(ROOT / "backend")]

from rag_rerank.common import B_CHUNKS, RERANKER_ID, RERANKER_REVISION, TOP_K, sha256_file  # noqa: E402

DEPTH, RRF_K = 50, 60


def document_rrf_full(chunks, lists):
    """Same rule as Retriever._document_rrf, but the full order and the fused score are kept."""
    fused, best = {}, {}
    for ranking in lists.values():
        seen = []
        for position, _ in ranking:
            key = chunks[position].document.doc_key
            if key in seen:
                continue
            seen.append(key)
            rank = len(seen)
            fused[key] = fused.get(key, 0.0) + 1 / (RRF_K + rank)
            if key not in best or (rank, position) < best[key]:
                best[key] = (rank, position)
    order = sorted(fused, key=lambda k: (-fused[k], best[k]))
    return [{"doc_key": k, "rrf_score": fused[k], "rep_chunk": best[k][1]} for k in order]


def top_chunks_per_doc(chunks, lists, n):
    rank = {}
    for ranking in lists.values():
        for r, (position, _) in enumerate(ranking, 1):
            rank[position] = min(rank.get(position, r), r)
    per_doc = {}
    for position in sorted(rank, key=lambda p: (rank[p], p)):
        per_doc.setdefault(chunks[position].document.doc_key, []).append(position)
    return {k: v[:n] for k, v in per_doc.items()}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--env-file", type=Path, required=True)
    p.add_argument("--gold", type=Path, required=True)
    p.add_argument("--cache", default="storage/hf_cache")
    p.add_argument("--out", type=Path, default=Path("storage/rag/rerank/candidates.json"))
    args = p.parse_args(argv)

    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step2.corpus import load_corpus
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold

    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)
    queries = list(gold.queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("dev only")
    embedder = BgeM3(PINNED_REVISION, "cpu", cache_folder=args.cache)
    qvec = {q.query: embedder.encode([q.query])[0] for q in queries}
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", embedder.spec.model_tag)
    retriever = Retriever(corpus, lambda s: qvec[s])

    entries, used = [], set()
    for q in queries:
        scope, not_applied = scope_from_gold(q.metadata_filters)
        lists = {n: retriever.rank_chunks(q.query, n, scope, DEPTH) for n in ("bm25", "dense")}
        rrf_order = document_rrf_full(corpus.chunks, lists)
        top5 = [d["doc_key"] for d in rrf_order[:TOP_K]]
        expected = [h.doc_key for h in retriever.search(q.query, "hybrid_doc", scope, TOP_K, DEPTH)]
        if top5 != expected:
            raise AssertionError(f"{q.query_id}: baseline Top 5 not reproduced")
        b = top_chunks_per_doc(corpus.chunks, lists, B_CHUNKS)
        used.update(d["rep_chunk"] for d in rrf_order)
        used.update(p for ps in b.values() for p in ps)
        entries.append({"query_id": q.query_id, "query": q.query, "scope": scope.as_dict(),
                        "gold_filter_keys_not_applied": list(not_applied),
                        "candidate_documents": len(rrf_order), "baseline_top5": top5,
                        "rrf_order": rrf_order, "b_chunks": b})

    chunk_table = {}
    for pos in sorted(used):
        c = corpus.chunks[pos]
        chunk_table[str(pos)] = {"chunk_ref": f"{c.document.doc_key}#{c.chunk_index}", "doc_key": c.document.doc_key,
                                 "chunk_index": c.chunk_index, "page_start": c.page_start, "page_end": c.page_end,
                                 "section_path": c.section_path, "index_text": c.index_text}
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        head = None
    data = {
        "meta": {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_head": head,
                 "labels_included": False, "split": "dev", "holdout_used": False, "offline_no_acl": True,
                 "gold_sha256": sha256_file(args.gold), "gold_split_counts": gold.split_counts,
                 "embedding_model": corpus.model_tag, "chunker_version": corpus.chunker_version,
                 "corpus_chunks": len(corpus.chunks), "depth": DEPTH, "rrf_k": RRF_K, "scope": "on",
                 "top_k": TOP_K, "b_chunks": B_CHUNKS, "baseline_top5_reproduced": True,
                 "reranker": {"model": RERANKER_ID, "revision": RERANKER_REVISION},
                 "chunk_position": "index into rag_step2 Corpus.chunks for this corpus/tag"},
        "chunks": chunk_table, "queries": entries,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1), encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    n_a = sum(len(e["rrf_order"]) for e in entries)
    n_b = sum(len(ps) for e in entries for ps in e["b_chunks"].values())
    print(json.dumps({"out": str(args.out), "sha256": digest, "queries": len(entries), "chunks": len(chunk_table),
                      "pairs_A": n_a, "pairs_B": n_b,
                      "candidates_per_query_mean": round(n_a / len(entries), 1)}, indent=1))


if __name__ == "__main__":
    main()
