"""E1 (retriever comparison) and E2 (scope filter OFF/ON) on Gold dev only.

- Inputs are ``rag_step1.gold`` dev queries; ``evaluate_dev`` rejects anything that is not dev.
- Scope OFF exists only inside these offline experiment functions (isolated evaluation).
- Every report states ``offline_no_acl: true``: no search ACL is applied (format TBD, §5-A/§9).
"""

from collections import Counter
import statistics
import time

from rag_step1.metrics import evaluate_dev, score_query
from rag_step2.ranking import BM25_B, BM25_K1, RRF_K
from rag_step2.retriever import MAX_TOP_K, MODES, Retriever
from rag_step2.scope import GOLD_SCOPE_KEYS, UNRESTRICTED, scope_from_gold
from rag_step2 import tokenizer

DEFAULT_DEPTH = 50
SENSITIVITY_DEPTHS = (20, 50, 100)


def _latency(values_ms: list[float]) -> dict:
    ordered = sorted(values_ms)
    p95 = ordered[min(len(ordered) - 1, max(0, round(.95 * len(ordered)) - 1))]
    return {"p50_ms": round(statistics.median(ordered), 3), "p95_ms": round(p95, 3),
            "mean_ms": round(statistics.fmean(ordered), 3), "max_ms": round(ordered[-1], 3)}


def run_condition(retriever: Retriever, queries, mode: str, depth: int, scope_on: bool) -> dict:
    queries = list(queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("STEP 2 evaluates Gold dev only; holdout queries are rejected before searching")
    predictions, details, latencies = {}, [], []
    for q in queries:
        scope, not_applied = scope_from_gold(q.metadata_filters) if scope_on else (UNRESTRICTED, ())
        started = time.perf_counter()
        hits = retriever.search(q.query, mode, scope, top_k=MAX_TOP_K, depth=depth)
        latencies.append((time.perf_counter() - started) * 1000)
        ranked = [h.doc_key for h in hits]
        predictions[q.query_id] = ranked
        score = score_query(q.relevant_documents, ranked, MAX_TOP_K)
        detail = {"query_id": q.query_id, "query_type": q.query_type, "returned": ranked,
                  "relevant": sorted(q.relevant_documents),
                  "recall@5": score.recall if score else None, "mrr@5": score.mrr if score else None,
                  "ndcg@5": score.ndcg if score else None}
        if scope_on:
            excluded_docs = sorted({c.document.doc_key for c in retriever.corpus.chunks
                                    if not scope.allows(c.document)})
            detail.update({"scope": scope.as_dict(), "gold_filter_keys_not_applied": list(not_applied),
                           "documents_excluded_by_scope": len(excluded_docs),
                           "relevant_excluded_by_scope": sorted(q.relevant_documents & set(excluded_docs))})
        details.append(detail)
    metrics = evaluate_dev(queries, predictions, MAX_TOP_K)
    by_type = Counter(q.query_type for q in queries)
    return {"mode": mode, "depth": depth, "scope": "on" if scope_on else "off", "metrics": metrics,
            "retrieval_latency": _latency(latencies), "query_types": dict(sorted(by_type.items(), key=str)),
            "queries": details}


def common_header(retriever: Retriever, experiment_name: str) -> dict:
    corpus = retriever.corpus
    return {
        "experiment": experiment_name, "corpus": corpus.experiment, "chunker_version": corpus.chunker_version,
        "embedding_model": corpus.model_tag, "chunks": len(corpus.chunks),
        "documents": len({c.document.ref for c in corpus.chunks}),
        "split": "dev", "holdout_used": False, "e2e_scenarios_used": False,
        "offline_no_acl": True,
        "acl_note": "Search ACL format is TBD (contracts §5-A, §9); no ACL applied. Offline evaluation only.",
        "tokenizer": tokenizer.VERSION, "bm25": {"k1": BM25_K1, "b": BM25_B, "field": "index_text"},
        "rrf_k": RRF_K, "top_k": MAX_TOP_K, "grouping": "document version, best chunk represents it",
        "latency_scope": "retrieval only (BM25 + dense scoring + fusion + grouping); query embeddings precomputed",
    }


def run_e1(retriever: Retriever, queries, depths=SENSITIVITY_DEPTHS) -> dict:
    report = common_header(retriever, "E1")
    report.update({"scope": "off (isolated offline comparison)", "default_depth": DEFAULT_DEPTH,
                   "conditions": [run_condition(retriever, queries, m, d, scope_on=False)
                                  for d in depths for m in MODES]})
    return report


def run_e2(retriever: Retriever, queries, depth: int = DEFAULT_DEPTH) -> dict:
    report = common_header(retriever, "E2")
    queries = list(queries)
    not_applied = Counter(k for q in queries for k in scope_from_gold(q.metadata_filters)[1])
    report.update({
        "depth": depth,
        "scope_rule": "contracts §5-A: scope NULL -> no filter; else document value = scope value OR NULL",
        "gold_scope_mapping": GOLD_SCOPE_KEYS,
        "gold_filter_keys_not_applied": dict(sorted(not_applied.items())),
        "gold_filter_keys_not_applied_reason": {
            "approval_status": "search must not filter by approval status (contracts §5-A judgement boundary)",
            "document_role": "not part of the contract search scope (§5-A)"},
        "queries_without_scope_filter": sum(1 for q in queries if scope_from_gold(q.metadata_filters)[0]
                                             == UNRESTRICTED),
        "conditions": [run_condition(retriever, queries, m, depth, scope_on=on) for m in MODES for on in (False, True)],
    })
    return report
