"""X8-c offline experiment: X8-b negation rule applied to BOTH BM25 and the dense QUERY (Dev24 overlay evaluation).

  PYTHONPATH=ai;backend python -m rag_x8c freeze
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_x8c run --rules-sha256 <hex>

Frozen rule (x8c-negation-dense-v1):
- Parsing = rag_x8b.split_negations (unchanged). BM25 tokens = rag_x8b.bm25_tokens (identical to X8-b).
- Dense query text (only when a marker is found) = the query with every excluded part A and its marker removed
  (clause prefix before A is kept), plus protected identifiers found in A appended. Only this query is re-embedded
  with the same pinned BGE-M3 (CPU); document embeddings are unchanged.
- Queries without a marker: identical to X4-a (asserted). Scope, N=100 chunks, document RRF k=60 unchanged.
- No type demotion, no hard-negative penalty, no weights, no query- or document-specific condition.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import statistics as st
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ai"), str(ROOT / "backend")]

from rag_x8b.__main__ import CLAUSE, MARKERS, bm25_tokens, split_negations  # noqa: E402

OUT = ROOT / "storage" / "rag" / "dev24"
RULES = OUT / "x8c-rules.json"


def rules_core():
    return {"version": "x8c-negation-dense-v1", "parsing": "rag_x8b.split_negations (x8b-negation-v1)",
            "markers": list(MARKERS), "bm25": "rag_x8b.bm25_tokens (identical to X8-b)",
            "dense_query": "query minus each (A + marker); clause prefix kept; protected identifiers of A appended",
            "document_embeddings": "unchanged", "depth_chunks": 100, "rrf_k": 60,
            "no_negation": "identical to X4-a", "evaluation": "Dev24 gold-overlay.json, neutral removed before scoring"}


def dense_query(query: str) -> tuple[str, list[str]]:
    from rag_step2.tokenizer import IDENTIFIER
    text, protected = query, []
    while True:
        m = re.search("(" + "|".join(MARKERS) + ")", text)
        if not m:
            break
        before = text[:m.start()]
        cut = max([b.end() for b in CLAUSE.finditer(before)] + [0])
        protected += IDENTIFIER.findall(before[cut:])
        text = (before[:cut] + " " + text[m.end():]).strip()
    text = re.sub(r"\s+", " ", text).strip()
    return (" ".join([text] + protected) if protected else text), protected


def cmd_freeze(args):
    if RULES.exists():
        raise SystemExit("x8c-rules.json exists; refusing to overwrite")
    RULES.write_text(json.dumps(rules_core(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(hashlib.sha256(RULES.read_bytes()).hexdigest())


def cmd_run(args):
    if hashlib.sha256(RULES.read_bytes()).hexdigest() != args.rules_sha256 or \
            json.loads(RULES.read_text(encoding="utf-8")) != rules_core():
        raise ValueError("rules changed after freeze")
    out_path = OUT / "x8c-dev24-eval.json"
    if out_path.exists():
        raise SystemExit("x8c-dev24-eval.json exists; refusing to overwrite")
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_step2.corpus import load_corpus
    from rag_step2.ranking import dense_search
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold
    from rag_step2.tokenizer import tokenize
    from rag_fusion.__main__ import bootstrap_ci, dev_extra_labels, sign_test
    from rag_x4.__main__ import fuse
    load_environment(ROOT / ".env.rag-local")
    xlsx = next((ROOT / "backend" / "dummy_data").glob("*.xlsx"))
    gold = {q.query_id: q for q in load_dev_gold(xlsx).queries}
    hard = {k: set(v) for k, v in dev_extra_labels(xlsx).items()}
    ov = json.loads((OUT / "gold-overlay.json").read_text(encoding="utf-8"))
    ids = [q for q in sorted(gold) if q not in ov["excluded_queries"]]
    rel = {q: set(ov["relevant_overrides"].get(q, gold[q].relevant_documents)) for q in ids}
    neutral = ov["neutral_documents"]
    x8b = json.loads((OUT / "x8b-dev24-eval.json").read_text(encoding="utf-8"))["per_query"]
    emb = BgeM3(PINNED_REVISION, "cpu", cache_folder=str(ROOT / "storage" / "hf_cache"))
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", emb.spec.model_tag)
    dq = {q: dense_query(gold[q].query) for q in ids}
    qv_orig = {q: emb.encode([gold[q].query])[0] for q in ids}
    qv_new = {q: (emb.encode([dq[q][0]])[0] if split_negations(gold[q].query) else qv_orig[q]) for q in ids}
    r = Retriever(corpus, lambda s: None)
    C = corpus.chunks

    def doc_list(chunks):
        seen, out = set(), []
        for p, _ in chunks:
            k = C[p].document.doc_key
            if k not in seen:
                seen.add(k)
                out.append((k, p))
        return out

    rows, info = {}, {}
    for q in ids:
        g = gold[q]
        sc, _ = scope_from_gold(g.metadata_filters)
        allowed = r.allowed(sc)
        neg = bool(split_negations(g.query))
        toks, meta = bm25_tokens(g.query)
        bm_orig = doc_list(r.bm25.search(tokenize(g.query), 100, allowed))
        bm_neg = doc_list(r.bm25.search(toks, 100, allowed))
        de_orig = doc_list(dense_search(r.vectors, qv_orig[q], 100, allowed))
        de_new = doc_list(dense_search(r.vectors, qv_new[q], 100, allowed))
        lists = {"x4a": fuse({"bm25": bm_orig, "dense": de_orig}, ["bm25", "dense"]),
                 "x8b": fuse({"bm25": bm_neg, "dense": de_orig}, ["bm25", "dense"]),
                 "x8c": fuse({"bm25": bm_neg, "dense": de_new}, ["bm25", "dense"])}
        if not neg and not (lists["x8c"] == lists["x8b"] == lists["x4a"]):
            raise AssertionError(f"{q}: changed without a negation marker")
        res = {}
        for name, fused in lists.items():
            ranking = [d for d in fused if d not in neutral.get(q, [])]
            if name == "x8b" and ranking[:10] != x8b[q]["x8b"]["top10"]:
                raise AssertionError(f"{q}: X8-b not reproduced")
            if name == "x4a" and ranking[:10] != x8b[q]["x4a"]["top10"]:
                raise AssertionError(f"{q}: X4-a not reproduced")
            m = {}
            for k in (5, 10):
                s = score_query(rel[q], ranking[:k], k)
                m[f"recall@{k}"], m[f"mrr@{k}"], m[f"ndcg@{k}"] = s.recall, s.mrr, s.ndcg
                m[f"hn@{k}"] = len(set(ranking[:k]) & hard.get(q, set()))
            m["top10"] = ranking[:10]
            m["rank"] = {d: (ranking.index(d) + 1 if d in ranking else None) for d in sorted(rel[q] | hard.get(q, set()))}
            res[name] = m
        watch = sorted(rel[q] | hard.get(q, set()))
        res["bm25_doc_rank"] = {"orig": {d: next((i + 1 for i, (k_, _) in enumerate(bm_orig) if k_ == d), None) for d in watch},
                                "neg": {d: next((i + 1 for i, (k_, _) in enumerate(bm_neg) if k_ == d), None) for d in watch}}
        res["dense_doc_rank"] = {"orig": {d: next((i + 1 for i, (k_, _) in enumerate(de_orig) if k_ == d), None) for d in watch},
                                 "new": {d: next((i + 1 for i, (k_, _) in enumerate(de_new) if k_ == d), None) for d in watch}}
        rows[q] = res
        info[q] = {"query": g.query, "negation": neg, "dense_query": dq[q][0] if neg else g.query,
                   "protected_identifiers": dq[q][1], "bm25_tokens": toks, **{k: v for k, v in meta.items() if k != "negation"}}
    M = ("recall@5", "recall@10", "mrr@10", "ndcg@10")
    summary = {n: {m: round(st.fmean(rows[q][n][m] for q in ids), 4) for m in M} |
                  {"hn@5": sum(rows[q][n]["hn@5"] for q in ids), "hn@10": sum(rows[q][n]["hn@10"] for q in ids)}
               for n in ("x4a", "x8b", "x8c")}
    changes = {}
    for ref in ("x4a", "x8b"):
        for m in M + ("hn@10",):
            d = [rows[q]["x8c"][m] - rows[q][ref][m] for q in ids]
            up = [q for q, x in zip(ids, d) if x > 1e-12]
            dn = [q for q, x in zip(ids, d) if x < -1e-12]
            changes[f"x8c_vs_{ref}_{m}"] = {"delta": round(st.fmean(d), 4), "up": up, "down": dn,
                                            "bootstrap95": bootstrap_ci(d), "sign_test_p": sign_test(len(up), len(dn))}
    lost = [(q, d, rows[q]["x4a"]["rank"][d], rows[q]["x8c"]["rank"][d]) for q in ids for d in sorted(rel[q])
            if (rows[q]["x4a"]["rank"][d] or 999) <= 10 < (rows[q]["x8c"]["rank"][d] or 999)]
    gained = [(q, d, rows[q]["x4a"]["rank"][d], rows[q]["x8c"]["rank"][d]) for q in ids for d in sorted(rel[q])
              if (rows[q]["x8c"]["rank"][d] or 999) <= 10 < (rows[q]["x4a"]["rank"][d] or 999)]
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rules_sha256": args.rules_sha256,
              "overlay_sha256": hashlib.sha256((OUT / "gold-overlay.json").read_bytes()).hexdigest(),
              "queries": len(ids), "negation_queries": [q for q in ids if info[q]["negation"]],
              "summary": summary, "changes": changes, "gained_top10_vs_x4a": gained, "lost_top10_vs_x4a": lost,
              "query_info": info, "per_query": rows}
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("queries", "negation_queries", "summary", "gained_top10_vs_x4a", "lost_top10_vs_x4a")} |
                     {"changes": {k: {x: v[x] for x in ("delta", "up", "down", "bootstrap95")} for k, v in changes.items()}},
                     ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze")
    r = sub.add_parser("run")
    r.add_argument("--rules-sha256", required=True)
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
