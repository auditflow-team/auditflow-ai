"""E3 comparison helpers (Gold dev only, fixed retrieval settings).

Fixed for every arm: ``hybrid_doc``, N=50, RRF k=60, Top 5, Scope ON, pinned BGE-M3, same dev query
embeddings. Only the chunking (and, for E3-B, the embedding pipeline it requires) differs.
"""

import statistics

from chunker.document import non_ws_len
from rag_step2.experiments import run_condition

MODE, DEPTH, TOP_K = "hybrid_doc", 50, 5
STRUCTURE_MAX_CHARS = 800  # current setting (non-whitespace characters)
FIXED_CURRENT_SIZE = 500  # current setting (characters incl. whitespace)
# Pre-registered before any E3 retrieval run: interpolated from the design probe so the mean BGE-M3
# token count of Fixed chunks matches Structure-800 (157.5). Not tuned on dev results.
FIXED_MATCHED_SIZE = 475
METRICS = ("recall@5", "mrr@5", "ndcg@5")


def run_arm(retriever, queries) -> dict:
    queries = list(queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("E3 evaluates Gold dev only; holdout queries are rejected before searching")
    return run_condition(retriever, queries, MODE, DEPTH, scope_on=True)


def per_query(condition) -> dict:
    return {q["query_id"]: q for q in condition["queries"]}


def changes(base_condition, other_condition) -> dict:
    """Queries whose metric is higher / lower in ``other`` than in ``base``."""
    base, other = per_query(base_condition), per_query(other_condition)
    if set(base) != set(other):
        raise ValueError("Conditions must cover the same queries")
    out = {}
    for m in METRICS:
        better = sorted(k for k in base if other[k][m] > base[k][m] + 1e-12)
        worse = sorted(k for k in base if other[k][m] < base[k][m] - 1e-12)
        out[m] = {"improved": better, "worsened": worse, "unchanged": len(base) - len(better) - len(worse)}
    return out


def top5_agreement(a_condition, b_condition) -> dict:
    a, b = per_query(a_condition), per_query(b_condition)
    differing = sorted(k for k in a if a[k]["returned"] != b[k]["returned"])
    return {"queries": len(a), "identical_top5": len(a) - len(differing), "differing": differing,
            "metrics_equal": a_condition["metrics"] == b_condition["metrics"]}


def size_stats(chunks_per_document, token_counts) -> dict:
    texts = [c.text for doc in chunks_per_document for c in doc]
    if len(texts) != len(token_counts):
        raise ValueError("token counts must align with chunks")

    def stat(xs):
        s = sorted(xs)
        pick = lambda p: s[min(len(s) - 1, round(p * (len(s) - 1)))]
        return {"mean": round(statistics.fmean(s), 1), "p50": pick(.5), "p95": pick(.95), "max": s[-1]}

    return {"chunks": len(texts), "chars_with_whitespace": stat([len(t) for t in texts]),
            "chars_non_whitespace": stat([non_ws_len(t) for t in texts]), "bge_m3_tokens_index_text": stat(token_counts)}
