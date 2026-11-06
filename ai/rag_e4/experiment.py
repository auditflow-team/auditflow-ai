"""E4 arms on Gold dev 30: baseline vs E4-a (BM25 header) vs E4-b (BM25 + dense header).

Fixed conditions: Structure corpus, ``hybrid_doc``, N=50, RRF k=60, Scope ON, Top 5, same BGE-M3
revision, same precomputed dev query embeddings. ``offline_no_acl: true`` (search ACL format TBD).
"""

import time

from rag_step2.experiments import _latency, run_condition
from rag_step2.ranking import RRF_K
from rag_step2.retriever import Retriever
from rag_step2.tokenizer import IDENTIFIER
from rag_e4.enrichment import HEADER_VERSION

MODE, DEPTH, TOP_K = "hybrid_doc", 50, 5
ARMS = ("baseline", "e4a", "e4b")
ARM_DESCRIPTION = {
    "baseline": "stored index_text for BM25 and stored embeddings for dense",
    "e4a": "metadata header + index_text for BM25 only; stored embeddings for dense",
    "e4b": "metadata header + index_text for BM25 and for dense (re-embedded in memory, same model)",
}


def build_retrievers(corpus, encode_query, header_texts, header_vectors) -> tuple[dict, dict]:
    """Return retrievers per arm and the BM25 index build time per arm (seconds)."""
    retrievers, build_seconds = {}, {}
    for arm, texts, vectors in (("baseline", None, None), ("e4a", header_texts, None),
                                ("e4b", header_texts, header_vectors)):
        started = time.perf_counter()
        retrievers[arm] = Retriever(corpus, encode_query, bm25_texts=texts, vectors=vectors)
        build_seconds[arm] = round(time.perf_counter() - started, 4)
    return retrievers, build_seconds


def run_e4(retrievers: dict, queries) -> dict:
    queries = list(queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("E4 evaluates Gold dev only; holdout queries are rejected before searching")
    conditions = {arm: run_condition(retrievers[arm], queries, MODE, DEPTH, scope_on=True) for arm in ARMS}
    per_query = {arm: {q["query_id"]: q for q in c["queries"]} for arm, c in conditions.items()}
    base = per_query["baseline"]

    def changes(arm: str, metric: str) -> dict:
        better = sorted(k for k in base if per_query[arm][k][metric] > base[k][metric] + 1e-12)
        worse = sorted(k for k in base if per_query[arm][k][metric] < base[k][metric] - 1e-12)
        return {"improved": better, "worsened": worse, "unchanged": len(base) - len(better) - len(worse)}

    ceilings = {q.query_id: min(TOP_K, len(q.relevant_documents)) / len(q.relevant_documents)
                for q in queries if q.relevant_documents}
    identifier_queries = sorted(q.query_id for q in queries if IDENTIFIER.search(q.query))
    baseline_failures = sorted(k for k, v in base.items() if v["recall@5"] is not None and v["recall@5"] < 1)

    def subset(ids) -> dict:
        out = {}
        for arm in ARMS:
            rows = [per_query[arm][k] for k in ids]
            out[arm] = {m: (sum(r[m] for r in rows) / len(rows) if rows else None)
                        for m in ("recall@5", "mrr@5", "ndcg@5")}
        return {"query_ids": list(ids), **out}

    return {
        "fixed_conditions": {"corpus": "structure", "mode": MODE, "depth": DEPTH, "rrf_k": RRF_K, "scope": "on",
                             "top_k": TOP_K, "header_version": HEADER_VERSION},
        "arms": ARM_DESCRIPTION,
        "conditions": {arm: {"metrics": c["metrics"], "retrieval_latency": c["retrieval_latency"],
                             "queries": c["queries"]} for arm, c in conditions.items()},
        "changes_vs_baseline": {arm: {m: changes(arm, m) for m in ("recall@5", "mrr@5", "ndcg@5")}
                                for arm in ("e4a", "e4b")},
        "recall_ceiling": {"queries_over_top_k": {k: round(v, 4) for k, v in ceilings.items() if v < 1},
                           "max_achievable_mean_recall@5": round(sum(ceilings.values()) / len(ceilings), 4)},
        "subsets": {
            "identifier_queries": {"definition": "dev queries whose text contains an identifier (tokenizer IDENTIFIER)",
                                   **subset(identifier_queries)},
            "baseline_failures": {"definition": "dev queries with baseline Recall@5 < 1 (E3 pre-analysis set)",
                                  **subset(baseline_failures)},
        },
    }


def latency_summary(values_ms: list[float]) -> dict:
    return _latency(values_ms)
