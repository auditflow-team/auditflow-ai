"""X9 offline experiment: bge-reranker-v2-m3 on top of X4-a and X8-c retrieval (Dev24 overlay). Separate experiment.

  PYTHONPATH=ai;backend python -m rag_x9 freeze
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_x9 export --config-sha256 <hex>      # CPU .venv, no labels
  <GPU venv> ai/rag_rerank/score_pairs.py --candidates storage/rag/dev24/x9-candidates.json --sha256 <hex> \
      --device cuda --batch-size 16 --arms B --dedupe-text --out storage/rag/dev24/x9-scores.json   (unchanged X2 scorer)
  PYTHONPATH=ai;backend python -m rag_x9 evaluate --config-sha256 <hex>                      # Gold overlay used only here

Frozen config (x9-rerank-v1): reranker = X2 method B (pinned bge-reranker-v2-m3, (query, index_text) pairs, up to 3
retrieved chunks per document, document score = max, byte-identical texts scored once). Top 20 documents of each
retrieval's document-RRF order are reranked; ranks 21+ keep their RRF order. Ties -> RRF order. Reranker query =
the ORIGINAL user query in both arms. Retrieval arms: x4a (BM25/dense top-100 chunks, RRF k=60) and x8c (rag_x8c
rule). Scope from Gold metadata_filters (as in all offline experiments), no ACL (offline_no_acl).
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import statistics as st
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ai"), str(ROOT / "backend")]

OUT = ROOT / "storage" / "rag" / "dev24"
CONFIG = OUT / "x9-config.json"
CANDS = OUT / "x9-candidates.json"
SCORES = OUT / "x9-scores.json"
TOP_RERANK, DEPTH = 20, 100


def config_core():
    from rag_rerank.common import B_CHUNKS, MAX_LENGTH, RERANKER_ID, RERANKER_REVISION
    return {"version": "x9-rerank-v1", "reranker": RERANKER_ID, "revision": RERANKER_REVISION, "method": "B",
            "b_chunks": B_CHUNKS, "max_length": MAX_LENGTH, "dedupe_text": True, "device": "cuda", "dtype": "float32",
            "batch_size": 16, "tf32": False, "rerank_top_docs": TOP_RERANK, "tail": "RRF order after rank 20",
            "ties": "RRF order", "reranker_query": "original user query (both arms)", "arms": ["x4a", "x8c"],
            "retrieval_depth_chunks": DEPTH, "rrf_k": 60, "evaluation": "Dev24 gold-overlay.json, neutral removed"}


def check(sha):
    if hashlib.sha256(CONFIG.read_bytes()).hexdigest() != sha or json.loads(CONFIG.read_text(encoding="utf-8")) != config_core():
        raise ValueError("config changed after freeze")


def cmd_freeze(args):
    if CONFIG.exists():
        raise SystemExit("x9-config.json exists; refusing to overwrite")
    CONFIG.write_text(json.dumps(config_core(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(hashlib.sha256(CONFIG.read_bytes()).hexdigest())


def cmd_export(args):
    check(args.config_sha256)
    if CANDS.exists():
        raise SystemExit("x9-candidates.json exists; refusing to overwrite")
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step2.corpus import load_corpus
    from rag_step2.ranking import dense_search
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold
    from rag_step2.tokenizer import tokenize
    from rag_rerank.common import B_CHUNKS
    from rag_rerank.export_candidates import document_rrf_full, top_chunks_per_doc
    from rag_x8b.__main__ import bm25_tokens, split_negations
    from rag_x8c.__main__ import dense_query
    load_environment(ROOT / ".env.rag-local")
    xlsx = next((ROOT / "backend" / "dummy_data").glob("*.xlsx"))
    gold = {q.query_id: q for q in load_dev_gold(xlsx).queries}   # query text + metadata_filters (scope) only
    ov = json.loads((OUT / "gold-overlay.json").read_text(encoding="utf-8"))
    ids = [q for q in sorted(gold) if q not in ov["excluded_queries"]]
    emb = BgeM3(PINNED_REVISION, "cpu", cache_folder=str(ROOT / "storage" / "hf_cache"))
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", emb.spec.model_tag)
    r = Retriever(corpus, lambda s: None)
    C = corpus.chunks
    entries, full, used = [], {}, set()
    for q in ids:
        g = gold[q]
        sc, _ = scope_from_gold(g.metadata_filters)
        allowed = r.allowed(sc)
        qv = emb.encode([g.query])[0]
        neg = bool(split_negations(g.query))
        qv_b = emb.encode([dense_query(g.query)[0]])[0] if neg else qv
        lists = {"x4a": {"bm25": r.bm25.search(tokenize(g.query), DEPTH, allowed), "dense": dense_search(r.vectors, qv, DEPTH, allowed)},
                 "x8c": {"bm25": r.bm25.search(bm25_tokens(g.query)[0], DEPTH, allowed), "dense": dense_search(r.vectors, qv_b, DEPTH, allowed)}}
        for arm, lst in lists.items():
            order = document_rrf_full(C, lst)
            b = top_chunks_per_doc(C, lst, B_CHUNKS)
            top = order[:TOP_RERANK]
            for d in top:
                used.add(d["rep_chunk"])
                used.update(b[d["doc_key"]])
            entries.append({"query_id": f"{arm}|{q}", "query": g.query, "scope": sc.as_dict(), "rrf_order": top,
                            "b_chunks": {d["doc_key"]: b[d["doc_key"]] for d in top}, "candidate_documents": len(order)})
            full[f"{arm}|{q}"] = [d["doc_key"] for d in order]
    chunk_table = {str(p): {"chunk_ref": f"{C[p].document.doc_key}#{C[p].chunk_index}", "doc_key": C[p].document.doc_key,
                            "chunk_index": C[p].chunk_index, "page_start": C[p].page_start, "page_end": C[p].page_end,
                            "section_path": C[p].section_path, "index_text": C[p].index_text} for p in sorted(used)}
    data = {"meta": {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "labels_included": False,
                     "config_sha256": args.config_sha256, "embedding_model": corpus.model_tag, "split": "dev",
                     "holdout_used": False, "offline_no_acl": True},
            "chunks": chunk_table, "queries": entries}
    CANDS.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1), encoding="utf-8")
    (OUT / "x9-full-rrf-order.json").write_text(json.dumps(full, ensure_ascii=False), encoding="utf-8")
    digest = hashlib.sha256(CANDS.read_bytes()).hexdigest()
    Path(str(CANDS) + ".sha256").write_text(f"{digest}  x9-candidates.json\n", encoding="utf-8")
    n_b = sum(len(ps) for e in entries for ps in e["b_chunks"].values())
    print(json.dumps({"candidates_sha256": digest, "entries": len(entries), "chunks": len(chunk_table), "pairs_B": n_b}, indent=1))


def cmd_evaluate(args):
    check(args.config_sha256)
    out_path = OUT / "x9-dev24-eval.json"
    if out_path.exists():
        raise SystemExit("x9-dev24-eval.json exists; refusing to overwrite")
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_fusion.__main__ import bootstrap_ci, dev_extra_labels, sign_test
    from rag_rerank.common import load_candidates, rerank
    cand_sha = Path(str(CANDS) + ".sha256").read_text().split()[0]
    data = load_candidates(CANDS, cand_sha)
    sc = json.loads(SCORES.read_text(encoding="utf-8"))
    if sc["candidates_sha256"] != cand_sha or not sc["environment"]["dedupe_text"]:
        raise ValueError("scores were not produced from this candidate file with dedupe")
    full = json.loads((OUT / "x9-full-rrf-order.json").read_text(encoding="utf-8"))
    xlsx = next((ROOT / "backend" / "dummy_data").glob("*.xlsx"))
    gold = {q.query_id: q for q in load_dev_gold(xlsx).queries}
    hard = {k: set(v) for k, v in dev_extra_labels(xlsx).items()}
    ov = json.loads((OUT / "gold-overlay.json").read_text(encoding="utf-8"))
    ids = [q for q in sorted(gold) if q not in ov["excluded_queries"]]
    rel = {q: set(ov["relevant_overrides"].get(q, gold[q].relevant_documents)) for q in ids}
    neutral = ov["neutral_documents"]
    x8c = json.loads((OUT / "x8c-dev24-eval.json").read_text(encoding="utf-8"))["per_query"]
    entries = {e["query_id"]: e for e in data["queries"]}
    rows = {}
    for q in ids:
        rows[q] = {}
        for arm in ("x4a", "x8c"):
            key = f"{arm}|{q}"
            base = full[key]
            reranked = [d for d, _, _ in rerank(entries[key], "B", sc["scores"]["B"][key])] + base[TOP_RERANK:]
            for stage, ranking in (("retrieval", base), ("rerank", reranked)):
                ranking = [d for d in ranking if d not in neutral.get(q, [])]
                if stage == "retrieval" and ranking[:10] != x8c[q][arm]["top10"]:
                    raise AssertionError(f"{key}: retrieval top10 differs from stored X8-c record")
                m = {}
                for k in (5, 10):
                    s = score_query(rel[q], ranking[:k], k)
                    m[f"recall@{k}"], m[f"mrr@{k}"], m[f"ndcg@{k}"] = s.recall, s.mrr, s.ndcg
                    m[f"hn@{k}"] = len(set(ranking[:k]) & hard.get(q, set()))
                m["top10"] = ranking[:10]
                m["rank"] = {d: (ranking.index(d) + 1 if d in ranking else None) for d in sorted(rel[q] | hard.get(q, set()))}
                rows[q][f"{arm}_{stage}"] = m
    names = ("x4a_retrieval", "x4a_rerank", "x8c_retrieval", "x8c_rerank")
    M = ("recall@5", "recall@10", "mrr@10", "ndcg@10")
    summary = {n: {m: round(st.fmean(rows[q][n][m] for q in ids), 4) for m in M} |
                  {"hn@5": sum(rows[q][n]["hn@5"] for q in ids), "hn@10": sum(rows[q][n]["hn@10"] for q in ids)} for n in names}
    def diff(a, b):
        out = {}
        for m in M + ("hn@5", "hn@10"):
            d = [rows[q][b][m] - rows[q][a][m] for q in ids]
            up = [q for q, x in zip(ids, d) if x > 1e-12]
            dn = [q for q, x in zip(ids, d) if x < -1e-12]
            out[m] = {"delta": round(st.fmean(d), 4), "up": up, "down": dn, "bootstrap95": bootstrap_ci(d),
                      "sign_test_p": sign_test(len(up), len(dn))}
        return out
    def moves(a, b, k=10):
        gained = [(q, d, rows[q][a]["rank"][d], rows[q][b]["rank"][d]) for q in ids for d in sorted(rel[q])
                  if (rows[q][b]["rank"][d] or 999) <= k < (rows[q][a]["rank"][d] or 999)]
        lost = [(q, d, rows[q][a]["rank"][d], rows[q][b]["rank"][d]) for q in ids for d in sorted(rel[q])
                if (rows[q][a]["rank"][d] or 999) <= k < (rows[q][b]["rank"][d] or 999)]
        first_drop = [(q, rows[q][a]["top10"][0], rows[q][b]["rank"].get(rows[q][a]["top10"][0]))
                      for q in ids if rows[q][a]["top10"][0] in rel[q] and rows[q][b]["top10"][0] != rows[q][a]["top10"][0]]
        hn_in = [(q, d, rows[q][a]["rank"][d], rows[q][b]["rank"][d]) for q in ids for d in sorted(hard.get(q, set()))
                 if (rows[q][b]["rank"][d] or 999) <= k < (rows[q][a]["rank"][d] or 999)]
        hn_out = [(q, d, rows[q][a]["rank"][d], rows[q][b]["rank"][d]) for q in ids for d in sorted(hard.get(q, set()))
                  if (rows[q][a]["rank"][d] or 999) <= k < (rows[q][b]["rank"][d] or 999)]
        return {"gained@10": gained, "lost@10": lost, "rank1_relevant_dropped": first_drop,
                "hn_entered@10": hn_in, "hn_left@10": hn_out}
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.config_sha256,
              "candidates_sha256": cand_sha, "score_environment": sc["environment"], "timings": sc["timings"],
              "memory": sc["memory"], "queries": len(ids), "summary": summary,
              "deltas": {"x4a_rerank_vs_x4a_retrieval": diff("x4a_retrieval", "x4a_rerank"),
                         "x8c_rerank_vs_x8c_retrieval": diff("x8c_retrieval", "x8c_rerank"),
                         "x8c_rerank_vs_x4a_rerank": diff("x4a_rerank", "x8c_rerank"),
                         "x8c_rerank_vs_x4a_retrieval": diff("x4a_retrieval", "x8c_rerank")},
              "moves": {"x4a": moves("x4a_retrieval", "x4a_rerank"), "x8c": moves("x8c_retrieval", "x8c_rerank")},
              "per_query": rows}
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"summary": summary, "moves": report["moves"],
                      "deltas": {k: {m: {x: v[x] for x in ("delta", "up", "down")} for m, v in d.items()} for k, d in report["deltas"].items()}},
                     ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze")
    for name in ("export", "evaluate"):
        s = sub.add_parser(name)
        s.add_argument("--config-sha256", required=True)
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "export": cmd_export, "evaluate": cmd_evaluate}[args.cmd](args)


if __name__ == "__main__":
    main()
