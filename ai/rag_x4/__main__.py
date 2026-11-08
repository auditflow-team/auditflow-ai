"""X4 offline experiment: candidate depth, document-level dense list, metadata BM25 list (Gold dev 30 only).

  PYTHONPATH=ai;backend python -m rag_x4 freeze --out storage/rag/x4/config.json
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_x4 run --config storage/rag/x4/config.json --sha256 <hex> \
      --env-file .env.rag-local --gold <xlsx> --cache storage/hf_cache --out storage/rag/x4

Pre-registered (config frozen + hashed before the run; not changed after seeing results):
- Depth unit is CHUNKS (Retriever.rank_chunks). baseline N=50; x4a100 N=100; x4a200 N=200 (both BM25 and dense).
- x4b: baseline lists + document-level dense list = every Scope-allowed document ranked by its max chunk cosine
  over the stored embeddings (no cutoff; no new embeddings).
- x4c: baseline lists + metadata BM25 list over one text per document: "title document_number document_type"
  (existing tokenizer id-prefix+hangul-bigram-v1, k1=1.2, b=0.75), every Scope-allowed document with score > 0.
  No Gold/workbook label, approval status, version, date, doc_key or evidence_type_codes from Action Items.
- Fusion: document RRF k=60, equal weights; ties by (best rank in any list, representative chunk position).
  Representative position: chunk lists -> the chunk that produced the rank; doc-dense -> best chunk;
  metadata -> the document's first chunk.
Offline: allowed set = Scope mask (search ACL format TBD, offline_no_acl).
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

RRF_K = 60
CONDITIONS = {
    "baseline": {"depth": 50, "lists": ["bm25", "dense"]},
    "x4a100": {"depth": 100, "lists": ["bm25", "dense"]},
    "x4a200": {"depth": 200, "lists": ["bm25", "dense"]},
    "x4b": {"depth": 50, "lists": ["bm25", "dense", "doc_dense"]},
    "x4c": {"depth": 50, "lists": ["bm25", "dense", "meta_bm25"]},
}
META_FIELDS = ("title", "document_number", "document_type")
KS = (5, 10)


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def cmd_freeze(args):
    from rag_step2 import tokenizer
    from rag_step2.ranking import BM25_B, BM25_K1
    config = {"version": "x4-config-v1", "rrf_k": RRF_K, "weights": "equal", "depth_unit": "chunks",
              "conditions": CONDITIONS, "meta_fields": list(META_FIELDS), "meta_join": " ",
              "meta_tokenizer": tokenizer.VERSION, "meta_bm25": {"k1": BM25_K1, "b": BM25_B, "min_score": "> 0"},
              "doc_dense": "max chunk cosine over stored embeddings, all Scope-allowed documents",
              "ties": "(best rank in any list, representative chunk position)",
              "excluded_signals": ["approval_status", "version", "effective dates", "Gold labels",
                                   "workbook evaluation columns", "Action Item evidence_type_codes", "doc_key",
                                   "new dictionary terms"]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(config, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    print(digest)


def chunk_doc_list(retriever, query, mode, scope, depth):
    seen, out = set(), []
    for position, _ in retriever.rank_chunks(query, mode, scope, depth):
        key = retriever.corpus.chunks[position].document.doc_key
        if key not in seen:
            seen.add(key)
            out.append((key, position))
    return out


def doc_dense_list(retriever, qvec, allowed):
    chunks = retriever.corpus.chunks
    scores = retriever.vectors @ np.asarray(qvec, dtype=np.float32)
    best = {}
    for position in np.flatnonzero(allowed):
        key = chunks[position].document.doc_key
        s = float(scores[position])
        if key not in best or s > best[key][0]:
            best[key] = (s, int(position))
    return sorted(((k, p) for k, (_, p) in best.items()), key=lambda x: (-best[x[0]][0], x[1]))


def fuse(lists, names):
    fused, best = {}, {}
    for name in names:
        for rank, (key, position) in enumerate(lists[name], 1):
            fused[key] = fused.get(key, 0.0) + 1 / (RRF_K + rank)
            if key not in best or (rank, position) < best[key]:
                best[key] = (rank, position)
    return sorted(fused, key=lambda k: (-fused[k], best[k]))


def latency(values):
    o = sorted(values)
    return {"p50_ms": round(statistics.median(o), 3), "p95_ms": round(o[min(len(o) - 1, round(.95 * len(o)) - 1)], 3),
            "mean_ms": round(statistics.fmean(o), 3), "max_ms": round(o[-1], 3)}


def cmd_run(args):
    from sqlalchemy import create_engine, text
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_step1.pipeline import write_report
    from rag_step2.corpus import load_corpus
    from rag_step2.ranking import Bm25Index
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold
    from rag_step2.tokenizer import tokenize
    from rag_fusion.__main__ import bootstrap_ci, dev_extra_labels, sign_test

    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if config["conditions"] != CONDITIONS or tuple(config["meta_fields"]) != META_FIELDS:
        raise ValueError("code and frozen config differ")
    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)
    queries = list(gold.queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("dev only")
    hard = dev_extra_labels(args.gold)
    url = os.environ["RAG_STRUCTURE_DATABASE_URL"]
    engine = create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
    with engine.connect() as c:
        meta = {r.doc_key: dict(r._mapping) for r in c.execute(text(
            "SELECT doc_key, title, document_number, document_type FROM public.documents"))}
    engine.dispose()
    embedder = BgeM3(PINNED_REVISION, "cpu", cache_folder=args.cache)
    qvec = {q.query: embedder.encode([q.query])[0] for q in queries}
    corpus = load_corpus(url, "structure", embedder.spec.model_tag)
    retriever = Retriever(corpus, lambda s: qvec[s])

    doc_objs, first_pos = {}, {}
    for position, ch in enumerate(corpus.chunks):
        key = ch.document.doc_key
        doc_objs.setdefault(key, ch.document)
        first_pos[key] = min(first_pos.get(key, position), position)
    doc_keys = sorted(doc_objs)
    started = time.perf_counter()
    meta_texts = [" ".join(str(meta[k][f]) for f in META_FIELDS if meta[k][f]) for k in doc_keys]
    meta_index = Bm25Index([tokenize(t) for t in meta_texts])
    meta_build_ms = (time.perf_counter() - started) * 1000

    ranked = {c: {} for c in CONDITIONS}
    timing = {c: [] for c in CONDITIONS}
    list_sizes = {c: [] for c in CONDITIONS}
    for q in queries:
        scope, _ = scope_from_gold(q.metadata_filters)
        allowed = retriever.allowed(scope)
        for cond, spec in CONDITIONS.items():
            started = time.perf_counter()
            lists = {}
            for name in spec["lists"]:
                if name in ("bm25", "dense"):
                    lists[name] = chunk_doc_list(retriever, q.query, name, scope, spec["depth"])
                elif name == "doc_dense":
                    lists[name] = doc_dense_list(retriever, qvec[q.query], allowed)
                else:
                    scores = meta_index.scores(tokenize(q.query))
                    keep = [(k, s) for k, s in zip(doc_keys, scores) if s > 0 and doc_objs[k] and
                            scope.allows(doc_objs[k])]
                    lists[name] = [(k, first_pos[k]) for k, s in
                                   sorted(keep, key=lambda x: (-x[1], first_pos[x[0]]))]
            ranked[cond][q.query_id] = fuse(lists, spec["lists"])
            timing[cond].append((time.perf_counter() - started) * 1000)
            list_sizes[cond].append({n: len(v) for n, v in lists.items()})
        base_top5 = [h.doc_key for h in retriever.search(q.query, "hybrid_doc", scope, 5, 50)]
        if ranked["baseline"][q.query_id][:5] != base_top5:
            raise AssertionError(f"{q.query_id}: baseline Top 5 not reproduced")

    ids = [q.query_id for q in queries]
    rel = {q.query_id: set(q.relevant_documents) for q in queries}
    hn = {q.query_id: set(hard.get(q.query_id, [])) for q in queries}
    rows = {}
    for cond in CONDITIONS:
        rows[cond] = {}
        for i in ids:
            r = ranked[cond][i]
            m = {}
            for k in KS:
                s = score_query(rel[i], r[:k], k)
                m.update({f"recall@{k}": s.recall, f"mrr@{k}": s.mrr, f"ndcg@{k}": s.ndcg,
                          f"hn@{k}": len(set(r[:k]) & hn[i])})
            m["candidate_recall"] = len(rel[i] & set(r)) / len(rel[i])
            m["candidates"] = len(r)
            rows[cond][i] = m
    names = list(rows["baseline"][ids[0]])
    summary = {c: {m: round(float(np.mean([rows[c][i][m] for i in ids])), 4) for m in names} for c in CONDITIONS}
    for c in CONDITIONS:
        summary[c]["hn@10_total"] = sum(rows[c][i]["hn@10"] for i in ids)
        summary[c]["hn@5_total"] = sum(rows[c][i]["hn@5"] for i in ids)
        summary[c]["relevant_in_candidates"] = sum(len(rel[i] & set(ranked[c][i])) for i in ids)
        summary[c]["latency"] = latency(timing[c])
        summary[c]["mean_list_sizes_docs"] = {n: round(statistics.fmean(s[n] for s in list_sizes[c]), 1)
                                              for n in list_sizes[c][0]}
    rank_rows = [{"query": i, "doc": d, **{c: (ranked[c][i].index(d) + 1 if d in ranked[c][i] else None)
                                           for c in CONDITIONS}} for i in ids for d in sorted(rel[i])]
    base_missing = [r for r in rank_rows if r["baseline"] is None]
    base_deep = [r for r in rank_rows if r["baseline"] and r["baseline"] > 10]
    changes, movement = {}, {}
    for c in list(CONDITIONS)[1:]:
        changes[c] = {}
        for m in ("recall@10", "recall@5", "mrr@10", "ndcg@10", "mrr@5", "ndcg@5"):
            d = [rows[c][i][m] - rows["baseline"][i][m] for i in ids]
            up = [i for i, x in zip(ids, d) if x > 1e-12]
            dn = [i for i, x in zip(ids, d) if x < -1e-12]
            changes[c][m] = {"delta": round(float(np.mean(d)), 4), "improved": up, "worsened": dn,
                             "sign_test_p": sign_test(len(up), len(dn)), "bootstrap95": bootstrap_ci(d)}
        mv = {}
        for k in KS:
            mv[f"@{k}"] = {
                "gained": [(r["query"], r["doc"], r["baseline"], r[c]) for r in rank_rows
                           if r[c] and r[c] <= k and not (r["baseline"] and r["baseline"] <= k)],
                "lost": [(r["query"], r["doc"], r["baseline"], r[c]) for r in rank_rows
                         if r["baseline"] and r["baseline"] <= k and not (r[c] and r[c] <= k)]}
        mv["recovered_of_9_not_in_candidates"] = [(r["query"], r["doc"], r[c]) for r in base_missing if r[c] and r[c] <= 10]
        mv["now_in_candidates_of_9"] = [(r["query"], r["doc"], r[c]) for r in base_missing if r[c]]
        mv["recovered_of_16_deep"] = [(r["query"], r["doc"], r["baseline"], r[c]) for r in base_deep if r[c] and r[c] <= 10]
        mv["deep_rank_changes"] = [(r["query"], r["doc"], r["baseline"], r[c]) for r in base_deep]
        movement[c] = mv
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "gold_sha256": sha256_file(args.gold), "split": "dev", "holdout_used": False, "offline_no_acl": True,
              "embedding_model": corpus.model_tag, "corpus_chunks": len(corpus.chunks), "meta_index_build_ms": round(meta_build_ms, 3),
              "summary": summary, "changes": changes, "movement": movement, "rank_rows": rank_rows,
              "per_query": {c: {i: {"top10": ranked[c][i][:10], **rows[c][i]} for i in ids} for c in CONDITIONS}}
    write_report(args.out / "x4-eval.json", report)
    print(json.dumps({c: {k: v for k, v in s.items() if k not in ("latency",)} | {"p50_ms": s["latency"]["p50_ms"],
                      "p95_ms": s["latency"]["p95_ms"]} for c, s in summary.items()}, ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=Path("storage/rag/x4/config.json"))
    r = sub.add_parser("run")
    r.add_argument("--config", type=Path, default=Path("storage/rag/x4/config.json"))
    r.add_argument("--sha256", required=True)
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--gold", type=Path, required=True)
    r.add_argument("--cache", default="storage/hf_cache")
    r.add_argument("--out", type=Path, default=Path("storage/rag/x4"))
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
