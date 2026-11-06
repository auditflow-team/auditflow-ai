"""E3 pre-analysis (not the E3 chunking experiment): retrieval failure trace for
Structure + hybrid_doc, N=50, k=60, scope ON (Gold dev only, read-only).

Usage (worktree root): python ai/rag_e3/failure_analysis.py . storage/rag/e3/failure-analysis.json
"""
import json
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
out_path = Path(sys.argv[2])
sys.path[:0] = [str(root / "ai"), str(root / "backend")]

from openpyxl import load_workbook  # noqa: E402

from rag_step1.__main__ import load_environment  # noqa: E402
from rag_step1.embedding import BgeM3  # noqa: E402
from rag_step1.gold import load_dev_gold  # noqa: E402
from rag_step1.metrics import score_query  # noqa: E402
from rag_step2.corpus import load_corpus  # noqa: E402
from rag_step2.ranking import dense_search  # noqa: E402
from rag_step2.retriever import Retriever  # noqa: E402
from rag_step2.scope import scope_from_gold  # noqa: E402
from rag_step2.tokenizer import IDENTIFIER, tokenize  # noqa: E402

DEPTH, TOP_K = 50, 5
load_environment(root / ".env.rag-local")
xlsx = next((root / "backend/dummy_data").glob("*.xlsx"))
gold = load_dev_gold(xlsx)

# Dev-only extra labels (hard negatives / expected route). Holdout rows: only `split` is read, then skipped.
extra = {}
book = load_workbook(xlsx, read_only=True, data_only=True)
rows = iter(book["Gold Set"].values)
header = next(rows)
ix = {n: header.index(n) for n in header}
for r in rows:
    if not any(r) or r[ix["split"]] != "dev":
        continue
    hn = r[ix["hard_negative_doc_ids"]]
    extra[r[ix["query_id"]]] = {
        "hard_negatives": sorted(p.strip() for p in str(hn or "").split("|") if p.strip()),
        "expected_route": r[ix["expected_route"]]}
book.close()

embedder = BgeM3(device="cuda", cache_folder=str(root / "hf_cache"))
corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", embedder.spec.model_tag)
qvec = {q.query: embedder.encode([q.query])[0] for q in gold.queries}
retriever = Retriever(corpus, lambda s: qvec[s])
chunks = corpus.chunks
n_all = len(chunks)
doc_chunks = {}
for i, c in enumerate(chunks):
    doc_chunks.setdefault(c.document.doc_key, []).append(i)
doc_meta = {c.document.doc_key: c.document for c in chunks}


def doc_ranks(chunk_ranking):
    """doc_key -> (doc rank, best chunk_index, chunk rank) over a chunk ranking."""
    out = {}
    for chunk_rank, (pos, _) in enumerate(chunk_ranking, 1):
        key = chunks[pos].document.doc_key
        if key not in out:
            out[key] = (len(out) + 1, chunks[pos].chunk_index, chunk_rank)
    return out


report = []
for q in gold.queries:
    scope, not_applied = scope_from_gold(q.metadata_filters)
    hits = retriever.search(q.query, "hybrid_doc", scope, TOP_K, DEPTH)
    returned = [h.doc_key for h in hits]
    s = score_query(q.relevant_documents, returned, TOP_K)
    if s.recall == 1.0:
        continue
    allowed = retriever.allowed(scope)
    q_tokens = tokenize(q.query)
    # Full rankings (no depth cut) to see how far a missed document is; N=50 lists for the actual pool.
    bm25_full = retriever.bm25.search(q_tokens, n_all, allowed)
    dense_full = dense_search(corpus.vectors, qvec[q.query], n_all, allowed)
    bm25_n, dense_n = bm25_full[:DEPTH], dense_full[:DEPTH]
    fused = retriever.rank_chunks(q.query, "hybrid_doc", scope, DEPTH)
    fused_rank = {chunks[p].document.doc_key: i for i, (p, _) in enumerate(fused, 1)}
    r_bm25_full, r_dense_full = doc_ranks(bm25_full), doc_ranks(dense_full)
    r_bm25_n, r_dense_n = doc_ranks(bm25_n), doc_ranks(dense_n)
    q_ids = sorted({m.group().lower() for m in IDENTIFIER.finditer(q.query)})
    rel = []
    for key in sorted(q.relevant_documents):
        d = doc_meta.get(key)
        idx_text = " ".join(chunks[i].index_text for i in doc_chunks.get(key, []))
        tokens = set(tokenize(idx_text))
        rel.append({
            "doc_key": key, "title": d.title if d else None, "in_corpus": d is not None,
            "scope_allowed": bool(d and scope.allows(d)),
            "doc_scope": {"product_code": d.product_code, "lot_code": d.lot_code, "change_number": d.change_number} if d else None,
            "chunks": len(doc_chunks.get(key, [])),
            "bm25_doc_rank_full": r_bm25_full.get(key), "dense_doc_rank_full": r_dense_full.get(key),
            "in_bm25_N": key in r_bm25_n, "in_dense_N": key in r_dense_n,
            "hybrid_doc_rank": fused_rank.get(key),
            "query_identifiers_in_doc": [t for t in q_ids if t in tokens],
            "query_identifiers_missing": [t for t in q_ids if t not in tokens],
            "query_token_overlap": round(len(set(q_tokens) & tokens) / max(1, len(set(q_tokens))), 3),
            "returned_rank": returned.index(key) + 1 if key in returned else None,
        })
    hn = extra[q.query_id]["hard_negatives"]
    report.append({
        "query_id": q.query_id, "query": q.query, "query_type": q.query_type,
        "expected_route": extra[q.query_id]["expected_route"], "recall@5": s.recall, "mrr@5": s.mrr,
        "scope": scope.as_dict(), "gold_filter_keys_not_applied": list(not_applied),
        "query_identifiers": q_ids, "returned": returned,
        "returned_titles": [h.title for h in hits],
        "returned_hard_negatives": [k for k in returned if k in hn],
        "relevant": rel,
    })

out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_text(json.dumps({"config": {"corpus": "structure", "mode": "hybrid_doc", "depth": DEPTH, "rrf_k": 60,
                                           "scope": "on", "split": "dev", "holdout_used": False,
                                           "failure_definition": "Recall@5 < 1"},
                                "failures": report}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"failures: {len(report)} / {len(gold.queries)}")
