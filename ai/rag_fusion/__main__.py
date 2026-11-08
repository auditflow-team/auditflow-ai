"""Offline fusion experiment on Gold dev 30 (separate from the baseline code; nothing here is imported by it).

Run from repo root:
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_fusion --env-file .env.rag-local --gold <xlsx> \
      --device cpu --cache storage/hf_cache --out storage/rag/fusion

Pre-registered before the first run (not changed after seeing results):
- Fixed candidates: the existing Retriever.rank_chunks BM25 top-50 and dense top-50 chunk lists (Scope ON),
  grouped per document version (best chunk represents the document; its score is the document score).
- Sanity arm: document RRF re-implemented over those same lists must equal the baseline exactly.
- Score fusion arms: normalisation {minmax, zscore} x dense weight alpha {0.3, 0.5, 0.7}
  fused = alpha * norm(dense) + (1 - alpha) * norm(bm25); a document missing from a list gets that
  list's floor (minimum normalised value). Primary hypothesis: minmax, alpha=0.5. Others = sensitivity.
- Ties: (-fused, best rank in any list, chunk position), same rule as baseline document RRF.
Reads the experiment DB read-only (rag_step2.load_corpus). No ACL (offline_no_acl). Holdout never parsed.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from math import comb, log2
import os
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

DEPTH, TOP_K, RRF_K = 50, 5, 60
NORMS, ALPHAS = ("minmax", "zscore"), (0.3, 0.5, 0.7)
PRIMARY = "score_minmax_a0.5"
METRICS = ("recall@5", "mrr@5", "ndcg@5")


def doc_list(retriever, chunk_ranking):
    """[(doc_key, score, rank, chunk_position)] best chunk per document version, in list order."""
    out, seen = [], set()
    for position, score in chunk_ranking:
        doc = retriever.corpus.chunks[position].document
        if doc.ref in seen:
            continue
        seen.add(doc.ref)
        out.append((doc.doc_key, float(score), len(out) + 1, position))
    return out


def normalise(scores: list[float], how: str) -> list[float]:
    a = np.asarray(scores, dtype=np.float64)
    if a.size == 0:
        return []
    if how == "minmax":
        span = a.max() - a.min()
        return list((a - a.min()) / span) if span > 0 else [0.0] * a.size
    std = a.std()
    return list((a - a.mean()) / std) if std > 0 else [0.0] * a.size


def fuse(lists: dict, method: str, alpha: float | None = None) -> list[str]:
    best = {}  # doc -> (best rank, chunk position)
    for docs in lists.values():
        for key, _, rank, pos in docs:
            if key not in best or (rank, pos) < best[key]:
                best[key] = (rank, pos)
    fused = {k: 0.0 for k in best}
    if method == "rrf":
        for docs in lists.values():
            for key, _, rank, _ in docs:
                fused[key] += 1 / (RRF_K + rank)
    else:
        weights = {"dense": alpha, "bm25": 1 - alpha}
        for name, docs in lists.items():
            norm = dict(zip([d[0] for d in docs], normalise([d[1] for d in docs], method)))
            floor = min(norm.values()) if norm else 0.0
            for key in fused:
                fused[key] += weights[name] * norm.get(key, floor)
    return sorted(fused, key=lambda k: (-fused[k], best[k]))[:TOP_K]


def score(relevant, ranked):
    from rag_step1.metrics import score_query
    s = score_query(relevant, ranked, TOP_K)
    return {"recall@5": s.recall, "mrr@5": s.mrr, "ndcg@5": s.ndcg}


def bootstrap_ci(deltas, n=10000, seed=0):
    rng = np.random.default_rng(seed)
    d = np.asarray(deltas)
    means = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def sign_test(wins, losses):
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return round(min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n), 4)


def dev_extra_labels(xlsx: Path) -> dict:
    """hard_negative_doc_ids for dev rows only (holdout rows: only `split` is read, then skipped)."""
    from openpyxl import load_workbook
    book = load_workbook(xlsx, read_only=True, data_only=True)
    rows = iter(book["Gold Set"].values)
    header = next(rows)
    ix = {n: header.index(n) for n in header}
    out = {}
    for r in rows:
        if not any(r) or r[ix["split"]] != "dev":
            continue
        out[r[ix["query_id"]]] = sorted(p.strip() for p in str(r[ix["hard_negative_doc_ids"]] or "").split("|")
                                        if p.strip())
    book.close()
    return out


def failure_trace(q, lists, ranked, chunks_by_doc, hard_negatives, corpus):
    """Classify each relevant document missing from baseline Top 5 (heuristic labels)."""
    from rag_step2.tokenizer import IDENTIFIER
    ids = IDENTIFIER.findall(q.query)
    rows = []
    for doc in sorted(set(q.relevant_documents) - set(ranked)):
        ranks = {name: next((r for k, _, r, _ in docs if k == doc), None) for name, docs in lists.items()}
        present = [n for n, r in ranks.items() if r is not None]
        if not present:
            stage = "candidate_miss"
        elif len(present) == 1:
            stage = "single_list"
        else:
            stage = "both_lists_competition"
        fusion_drop = any(r is not None and r <= TOP_K for r in ranks.values())
        texts = chunks_by_doc.get(doc, [])
        meta = next((c.document for c in corpus.chunks if c.document.doc_key == doc), None)
        best_chunks = [corpus.chunks[pos] for docs in lists.values() for k, _, _, pos in docs if k == doc]
        context_loss = bool(best_chunks) and meta is not None and not any(
            (meta.title and meta.title in c.index_text) or (meta.document_number and meta.document_number in c.index_text)
            for c in best_chunks)
        id_absent = [i for i in ids if not any(i.lower() in t.lower() for t in texts)]
        rows.append({"doc": doc, "stage": stage, "list_ranks": ranks, "fusion_drop": fusion_drop,
                     "best_chunk_lacks_title_and_docnumber": context_loss if best_chunks else None,
                     "query_identifiers_absent_from_doc": id_absent})
    hn_in_top5 = [d for d in ranked if d in hard_negatives]
    return {"missed": rows, "query_identifiers": ids, "hard_negatives_in_top5": hn_in_top5}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--env-file", type=Path, required=True)
    p.add_argument("--gold", type=Path, required=True)
    p.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    p.add_argument("--cache", default="storage/hf_cache")
    p.add_argument("--out", type=Path, default=Path("storage/rag/fusion"))
    args = p.parse_args(argv)

    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step1.pipeline import write_report
    from rag_step2.corpus import load_corpus
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold

    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)
    queries = list(gold.queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("dev only")
    hard = dev_extra_labels(args.gold)
    embedder = BgeM3(PINNED_REVISION, args.device, cache_folder=args.cache)
    qvec = {q.query: embedder.encode([q.query])[0] for q in queries}
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", embedder.spec.model_tag)
    retriever = Retriever(corpus, lambda s: qvec[s])
    chunks_by_doc = {}
    for c in corpus.chunks:
        chunks_by_doc.setdefault(c.document.doc_key, []).append(c.index_text)

    arms = ["baseline", "rrf_reimpl"] + [f"score_{n}_a{a}" for n in NORMS for a in ALPHAS]
    per_query = {a: {} for a in arms}
    traces, candidates = {}, {}
    for q in queries:
        scope, _ = scope_from_gold(q.metadata_filters)
        base = [h.doc_key for h in retriever.search(q.query, "hybrid_doc", scope, TOP_K, DEPTH)]
        lists = {name: doc_list(retriever, retriever.rank_chunks(q.query, name, scope, DEPTH))
                 for name in ("bm25", "dense")}
        ranked = {"baseline": base, "rrf_reimpl": fuse(lists, "rrf")}
        for n in NORMS:
            for a in ALPHAS:
                ranked[f"score_{n}_a{a}"] = fuse(lists, n, a)
        for arm in arms:
            per_query[arm][q.query_id] = {"returned": ranked[arm], **score(q.relevant_documents, ranked[arm])}
        cand = {k for docs in lists.values() for k, *_ in docs}
        candidates[q.query_id] = {"bm25_docs": len(lists["bm25"]), "dense_docs": len(lists["dense"]),
                                  "union_docs": len(cand),
                                  "relevant_in_candidates": len(set(q.relevant_documents) & cand),
                                  "relevant": len(q.relevant_documents)}
        traces[q.query_id] = {"query_type": q.query_type, "relevant": sorted(q.relevant_documents),
                              **failure_trace(q, lists, base, chunks_by_doc, set(hard.get(q.query_id, [])), corpus),
                              "lists_top10": {n: [(k, round(s, 4), r) for k, s, r, _ in d[:10]] for n, d in lists.items()}}

    if per_query["rrf_reimpl"] != per_query["baseline"]:
        raise AssertionError("RRF re-implementation does not reproduce baseline; fixed-candidate premise broken")

    ids = [q.query_id for q in queries]
    summary = {}
    for arm in arms:
        rows = per_query[arm]
        m = {k: round(float(np.mean([rows[i][k] for i in ids])), 4) for k in METRICS}
        entry = {"metrics": m}
        if arm not in ("baseline", "rrf_reimpl"):
            entry["changes"] = {}
            for k in METRICS:
                d = [rows[i][k] - per_query["baseline"][i][k] for i in ids]
                up = [i for i, x in zip(ids, d) if x > 1e-12]
                dn = [i for i, x in zip(ids, d) if x < -1e-12]
                entry["changes"][k] = {"delta": round(float(np.mean(d)), 4), "improved": up, "worsened": dn,
                                       "sign_test_p": sign_test(len(up), len(dn)), "bootstrap95": bootstrap_ci(d)}
        summary[arm] = entry
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "gold_sha256": hashlib.sha256(args.gold.read_bytes()).hexdigest(),
        "embedding_model": corpus.model_tag, "chunks": len(corpus.chunks), "split": "dev", "holdout_used": False,
        "offline_no_acl": True,
        "fixed": {"corpus": "structure", "depth": DEPTH, "scope": "on", "top_k": TOP_K, "rrf_k": RRF_K,
                  "doc_score": "best chunk score per list", "missing_doc": "list floor", "primary": PRIMARY,
                  "norms": NORMS, "alphas": ALPHAS},
        "summary": summary, "per_query": per_query, "candidates": candidates, "baseline_trace": traces,
    }
    write_report(args.out / "fusion-structure.json", report)
    print(json.dumps({a: summary[a]["metrics"] | ({k: v["delta"] for k, v in summary[a].get("changes", {}).items()})
                      for a in arms}, indent=1))


if __name__ == "__main__":
    main()
