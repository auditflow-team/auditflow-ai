"""X8-b offline experiment: explicit-exclusion (negation) handling for the BM25 query only. Dev24 overlay evaluation.

  PYTHONPATH=ai;backend python -m rag_x8b freeze
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_x8b run --rules-sha256 <hex>

Frozen rule (x8b-negation-v1, deterministic, no LLM, no query- or document-specific condition):
- Markers (explicit exclusion only): 말고, 아닌, 아니라, 제외하고, 제외한, 빼고.
- Excluded part A = text from the clause start (string start or after , . ? ! ;) up to the marker; B = the rest.
- BM25 query tokens = tokenize(query) minus (tokens(A) ∪ tokens(marker)), except protected tokens:
  tokens of identifiers in A (rag_step2.tokenizer.IDENTIFIER) and tokens that also occur in B.
- Dense uses the ORIGINAL query embedding. Scope mask, N=100 chunks, document RRF k=60, index, embeddings unchanged.
- Queries without a marker get exactly the X4-a BM25 tokens (asserted: identical ranking).
Evaluation: storage/rag/dev24/gold-overlay.json (Dev24, neutral docs removed before scoring). Nothing in the baseline
code is modified; results go to storage/rag/dev24/x8b-*.json (never overwriting).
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

OUT = ROOT / "storage" / "rag" / "dev24"
RULES = OUT / "x8b-rules.json"
MARKERS = ("제외하고", "제외한", "아니라", "아닌", "말고", "빼고")
CLAUSE = re.compile(r"[,.?!;]")


def rules_core():
    return {"version": "x8b-negation-v1", "markers": list(MARKERS), "clause_boundary": "[,.?!;]",
            "excluded_part": "clause start .. marker", "protected": ["IDENTIFIER tokens in A", "tokens also in B"],
            "applies_to": "BM25 query only", "dense": "original query embedding", "depth_chunks": 100, "rrf_k": 60,
            "evaluation": "Dev24 gold-overlay.json, neutral removed before scoring"}


def split_negations(query: str):
    """Return [(A, marker, B)] for each explicit exclusion marker (plain substring match, fixed in advance)."""
    out = []
    for m in re.finditer(r"(" + "|".join(MARKERS) + r")", query):
        before = query[:m.start()]
        cut = max([b.end() for b in CLAUSE.finditer(before)] + [0])
        out.append((before[cut:].strip(), m.group(1), query[m.end():].strip()))
    return out


def bm25_tokens(query: str):
    from rag_step2.tokenizer import IDENTIFIER, tokenize
    base = tokenize(query)
    parts = split_negations(query)
    if not parts:
        return base, {"negation": False}
    remove, protected = set(), set()
    for a, marker, b in parts:
        b_tok = set(tokenize(b))
        id_tok = {t for ident in IDENTIFIER.findall(a) for t in tokenize(ident)}
        cand = set(tokenize(a)) | set(tokenize(marker))
        protected |= (cand & b_tok) | (cand & id_tok)
        remove |= cand - b_tok - id_tok
    kept = [t for t in base if t not in remove]
    return kept, {"negation": True, "parts": [{"A": a, "marker": mk, "B": b} for a, mk, b in parts],
                  "removed_tokens": sorted(remove), "protected_tokens": sorted(protected)}


def cmd_freeze(args):
    OUT.mkdir(parents=True, exist_ok=True)
    if RULES.exists():
        raise SystemExit("x8b-rules.json exists; refusing to overwrite")
    RULES.write_text(json.dumps(rules_core(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    print(hashlib.sha256(RULES.read_bytes()).hexdigest())


def cmd_run(args):
    if hashlib.sha256(RULES.read_bytes()).hexdigest() != args.rules_sha256 or \
            json.loads(RULES.read_text(encoding="utf-8")) != rules_core():
        raise ValueError("rules changed after freeze")
    out_path = OUT / "x8b-dev24-eval.json"
    if out_path.exists():
        raise SystemExit("x8b-dev24-eval.json exists; refusing to overwrite")
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_step2.corpus import load_corpus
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
    base_eval = json.loads((OUT / "x4a-dev24-eval.json").read_text(encoding="utf-8"))["per_query_dev24_overlay"]
    emb = BgeM3(PINNED_REVISION, "cpu", cache_folder=str(ROOT / "storage" / "hf_cache"))
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", emb.spec.model_tag)
    qv = {gold[q].query: emb.encode([gold[q].query])[0] for q in ids}
    r = Retriever(corpus, lambda s: qv[s])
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
        toks, meta = bm25_tokens(g.query)
        bm_base = doc_list(r.bm25.search(tokenize(g.query), 100, allowed))
        bm_exp = doc_list(r.bm25.search(toks, 100, allowed))
        dense = doc_list(r.rank_chunks(g.query, "dense", sc, 100))
        fused_base = fuse({"bm25": bm_base, "dense": dense}, ["bm25", "dense"])
        fused_exp = fuse({"bm25": bm_exp, "dense": dense}, ["bm25", "dense"])
        if fused_base[:10] != [d for d in base_eval[q]["top10"]] and q not in neutral:
            raise AssertionError(f"{q}: X4-a baseline not reproduced")
        if not meta["negation"] and fused_exp != fused_base:
            raise AssertionError(f"{q}: changed without a negation marker")
        res = {}
        for name, fused, bm in (("x4a", fused_base, bm_base), ("x8b", fused_exp, bm_exp)):
            ranking = [d for d in fused if d not in neutral.get(q, [])]
            m = {}
            for k in (5, 10):
                s = score_query(rel[q], ranking[:k], k)
                m[f"recall@{k}"], m[f"mrr@{k}"], m[f"ndcg@{k}"] = s.recall, s.mrr, s.ndcg
                m[f"hn@{k}"] = len(set(ranking[:k]) & hard.get(q, set()))
            m["top10"] = ranking[:10]
            m["rank"] = {d: (ranking.index(d) + 1 if d in ranking else None) for d in sorted(rel[q] | hard.get(q, set()))}
            m["bm25_doc_rank"] = {d: next((i + 1 for i, (k_, _) in enumerate(bm) if k_ == d), None)
                                  for d in sorted(rel[q] | hard.get(q, set()))}
            res[name] = m
        res["dense_doc_rank"] = {d: next((i + 1 for i, (k_, _) in enumerate(dense) if k_ == d), None)
                                 for d in sorted(rel[q] | hard.get(q, set()))}
        rows[q] = res
        info[q] = {"query": g.query, "bm25_tokens_x4a": tokenize(g.query), "bm25_tokens_x8b": toks, **meta}
    M = ("recall@5", "recall@10", "mrr@10", "ndcg@10")
    summary = {}
    for name in ("x4a", "x8b"):
        summary[name] = {m: round(st.fmean(rows[q][name][m] for q in ids), 4) for m in M} | \
                        {"hn@5": sum(rows[q][name]["hn@5"] for q in ids), "hn@10": sum(rows[q][name]["hn@10"] for q in ids)}
    changes = {}
    for m in M:
        d = [rows[q]["x8b"][m] - rows[q]["x4a"][m] for q in ids]
        up = [q for q, x in zip(ids, d) if x > 1e-12]
        dn = [q for q, x in zip(ids, d) if x < -1e-12]
        changes[m] = {"delta": round(st.fmean(d), 4), "improved": up, "worsened": dn,
                      "sign_test_p": sign_test(len(up), len(dn)), "bootstrap95": bootstrap_ci(d)}
    gained = [(q, d, rows[q]["x4a"]["rank"][d], rows[q]["x8b"]["rank"][d]) for q in ids for d in sorted(rel[q])
              if (rows[q]["x8b"]["rank"][d] or 99) <= 10 < (rows[q]["x4a"]["rank"][d] or 99)]
    lost = [(q, d, rows[q]["x4a"]["rank"][d], rows[q]["x8b"]["rank"][d]) for q in ids for d in sorted(rel[q])
            if (rows[q]["x4a"]["rank"][d] or 99) <= 10 < (rows[q]["x8b"]["rank"][d] or 99)]
    changed_queries = [q for q in ids if rows[q]["x8b"]["top10"] != rows[q]["x4a"]["top10"]]
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rules_sha256": args.rules_sha256,
              "overlay_sha256": hashlib.sha256((OUT / "gold-overlay.json").read_bytes()).hexdigest(),
              "queries": len(ids), "negation_queries": [q for q in ids if info[q]["negation"]],
              "summary": summary, "changes": changes, "gained_top10": gained, "lost_top10": lost,
              "top10_changed_queries": changed_queries, "query_info": info, "per_query": rows}
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("queries", "negation_queries", "summary", "gained_top10", "lost_top10",
                                             "top10_changed_queries")} | {"changes": {m: {x: v[x] for x in ("delta", "improved", "worsened", "bootstrap95")} for m, v in changes.items()}},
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
