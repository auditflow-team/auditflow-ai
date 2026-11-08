"""X3 offline experiment (Gold dev 30 only). Separate from baseline/service code; nothing imports this.

  PYTHONPATH=ai;backend python -m rag_x3 freeze   --out storage/rag/x3/rules.json
  PYTHONPATH=ai;backend python -m rag_x3 precheck --rules storage/rag/x3/rules.json --sha256 <hex> --env-file .env.rag-local --gold <xlsx>
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_x3 run --rules ... --sha256 ... --env-file ... --gold ... --cache storage/hf_cache

Conditions: baseline (document RRF over BM25 top-50 + dense top-50), x3a (+ exact document_number list),
x3b (+ CODE_HINTS evidence-type list), x3c (+ both). RRF k=60, equal weights, Scope ON, evaluation Top 10.
No hard filter; no approval/version/date signal; no Gold or workbook label used for ranking.
Offline: search ACL format is TBD, so the allowed set is the Scope mask only (offline_no_acl).
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

DEPTH, RRF_K = 50, 60
CONDITIONS = ("baseline", "x3a", "x3b", "x3c")
KS = (5, 10)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_rules(path: Path, expected: str) -> dict:
    if sha256_file(path) != expected:
        raise ValueError("rules.json hash mismatch")
    return json.loads(Path(path).read_text(encoding="utf-8"))


def cmd_freeze(args):
    from app.action_items.extraction import CODE_HINTS
    from app.master_data import EVIDENCE_TYPES
    from rag_x3.rules import RULE_VERSION, build_dictionary
    d = build_dictionary(CODE_HINTS, EVIDENCE_TYPES)
    rules = {"rule_version": RULE_VERSION, "rrf_k": RRF_K, "depth": DEPTH, "weights": "equal",
             "identifier_rule": "normalise = upper; [\\s_.-]+ -> '-'; strip '-'; full-string equality with document_number",
             "type_rule": "EVIDENCE_TYPES display + CODE_HINTS split on parens , · /; key = casefold no-space; "
                          "len>=2; drop terms mapping to >1 code; substring match on casefold no-space query",
             "type_list_rank": "documents with matched evidence_type_code inside the scope mask, by best dense chunk "
                               "score over the whole corpus; ties by chunk position",
             "fusion": "document RRF over each list's document ranks; ties by (best rank in any list, chunk position)",
             "source_code_hints": CODE_HINTS, "source_display_names": EVIDENCE_TYPES, **d}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rules, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    print(json.dumps({"sha256": digest, "terms": d["terms"], "dropped_ambiguous": d["dropped_ambiguous"]},
                     ensure_ascii=False, indent=1))


def _documents(url):
    from sqlalchemy import create_engine, text
    engine = create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
    with engine.connect() as c:
        rows = [dict(r._mapping) for r in c.execute(text(
            "SELECT doc_key, document_number, evidence_type_code, document_type FROM public.documents"))]
    engine.dispose()
    return {r["doc_key"]: r for r in rows}


def cmd_precheck(args):
    from rag_step1.__main__ import load_environment
    from rag_step1.gold import load_dev_gold
    from rag_fusion.__main__ import dev_extra_labels
    from app.action_items.extraction import CODE_HINTS
    from app.master_data import EVIDENCE_TYPES, DOCUMENT_TYPE_TO_CODE
    from rag_x3.rules import normalise_identifier, query_codes, query_identifiers
    rules = load_rules(args.rules, args.sha256)
    load_environment(args.env_file)
    docs = _documents(os.environ["RAG_STRUCTURE_DATABASE_URL"])
    norm = {}
    for k, d in docs.items():
        norm.setdefault(normalise_identifier(d["document_number"]), set()).add(d["document_number"])
    collisions = {n: sorted(v) for n, v in norm.items() if len(v) > 1}
    same_number = {}
    for k, d in docs.items():
        same_number.setdefault(d["document_number"], []).append(k)
    family = {n: [m for m in norm if m != n and m.startswith(n + "-")] for n in norm}
    family = {n: v for n, v in family.items() if v}
    codes_in_db = {}
    for d in docs.values():
        codes_in_db[d["evidence_type_code"]] = codes_in_db.get(d["evidence_type_code"], 0) + 1
    gold = load_dev_gold(args.gold)
    hard = dev_extra_labels(args.gold)
    per_query = []
    for q in gold.queries:
        ids = query_identifiers(q.query)
        matched = sorted(k for k, d in docs.items() if normalise_identifier(d["document_number"]) in ids)
        codes = query_codes(q.query, rules["terms"])
        typed = {k for k, d in docs.items() if d["evidence_type_code"] in codes}
        per_query.append({"query_id": q.query_id, "identifiers": ids, "identifier_matches": matched,
                          "codes": codes, "type_docs": len(typed),
                          "relevant_with_matched_code": sorted(set(q.relevant_documents) & typed),
                          "hard_negatives_with_matched_code": sorted(set(hard.get(q.query_id, [])) & typed)})
    report = {
        "normalisation_collisions": collisions,
        "same_document_number_multiple_docs": {n: v for n, v in same_number.items() if len(v) > 1},
        "prefix_families": family,
        "DEV-2507-03_vs_DEV-2507-03-INV_equal": normalise_identifier("DEV-2507-03") == normalise_identifier("DEV-2507-03-INV"),
        "code_hints_keys_subset_of_evidence_types": set(CODE_HINTS) <= set(EVIDENCE_TYPES),
        "db_codes_not_in_code_hints": sorted(set(codes_in_db) - set(CODE_HINTS)),
        "db_evidence_type_counts": dict(sorted(codes_in_db.items())),
        "document_type_to_code_consistent": sorted({(d["document_type"], d["evidence_type_code"]) for d in docs.values()
                                                    if DOCUMENT_TYPE_TO_CODE.get(d["document_type"], d["evidence_type_code"])
                                                    != d["evidence_type_code"]}),
        "queries": per_query,
    }
    out = args.rules.parent / "precheck.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1, default=list))


def document_lists(retriever, query, scope, qvec, docs, rules):
    """Return {list name: [(doc_key, chunk_position)]} in rank order for one query."""
    from rag_x3.rules import normalise_identifier, query_codes, query_identifiers
    chunks = retriever.corpus.chunks
    lists = {}
    for name in ("bm25", "dense"):
        seen, out = set(), []
        for position, _ in retriever.rank_chunks(query, name, scope, DEPTH):
            key = chunks[position].document.doc_key
            if key not in seen:
                seen.add(key)
                out.append((key, position))
        lists[name] = out
    allowed = retriever.allowed(scope)
    scores = retriever.vectors @ np.asarray(qvec, dtype=np.float32)
    best = {}
    for position in np.flatnonzero(allowed):
        key = chunks[position].document.doc_key
        s = float(scores[position])
        if key not in best or s > best[key][0] or (s == best[key][0] and position < best[key][1]):
            best[key] = (s, int(position))
    ids = query_identifiers(query)
    id_docs = [k for k in best if normalise_identifier(docs[k]["document_number"]) in ids]
    lists["identifier"] = sorted(((k, best[k][1]) for k in id_docs), key=lambda x: (-best[x[0]][0], x[1]))
    codes = query_codes(query, rules["terms"])
    type_docs = [k for k in best if docs[k]["evidence_type_code"] in codes]
    lists["type"] = sorted(((k, best[k][1]) for k in type_docs), key=lambda x: (-best[x[0]][0], x[1]))
    return lists, ids, codes


def fuse(lists, names):
    fused, best = {}, {}
    for name in names:
        for rank, (key, position) in enumerate(lists[name], 1):
            fused[key] = fused.get(key, 0.0) + 1 / (RRF_K + rank)
            if key not in best or (rank, position) < best[key]:
                best[key] = (rank, position)
    return sorted(fused, key=lambda k: (-fused[k], best[k])), fused


ARMS = {"baseline": ("bm25", "dense"), "x3a": ("bm25", "dense", "identifier"),
        "x3b": ("bm25", "dense", "type"), "x3c": ("bm25", "dense", "identifier", "type")}


def cmd_run(args):
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_step1.pipeline import write_report
    from rag_step2.corpus import load_corpus
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold
    from rag_fusion.__main__ import bootstrap_ci, dev_extra_labels, sign_test

    rules = load_rules(args.rules, args.sha256)
    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)
    queries = list(gold.queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("dev only")
    hard = dev_extra_labels(args.gold)
    docs = _documents(os.environ["RAG_STRUCTURE_DATABASE_URL"])
    embedder = BgeM3(PINNED_REVISION, "cpu", cache_folder=args.cache)
    qvec = {q.query: embedder.encode([q.query])[0] for q in queries}
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", embedder.spec.model_tag)
    retriever = Retriever(corpus, lambda s: qvec[s])

    rows, ranked, meta = {}, {c: {} for c in CONDITIONS}, {}
    for q in queries:
        scope, _ = scope_from_gold(q.metadata_filters)
        lists, ids, codes = document_lists(retriever, q.query, scope, qvec[q.query], docs, rules)
        for cond, names in ARMS.items():
            ranked[cond][q.query_id] = fuse(lists, names)[0]
        base_top5 = [h.doc_key for h in retriever.search(q.query, "hybrid_doc", scope, 5, DEPTH)]
        if ranked["baseline"][q.query_id][:5] != base_top5:
            raise AssertionError(f"{q.query_id}: baseline Top 5 not reproduced")
        meta[q.query_id] = {"identifiers": ids, "identifier_docs": [k for k, _ in lists["identifier"]],
                            "codes": codes, "type_docs": len(lists["type"]),
                            "bm25_docs": len(lists["bm25"]), "dense_docs": len(lists["dense"])}

    ids_ = [q.query_id for q in queries]
    rel = {q.query_id: set(q.relevant_documents) for q in queries}
    hn = {q.query_id: set(hard.get(q.query_id, [])) for q in queries}
    for cond in CONDITIONS:
        rows[cond] = {}
        for i in ids_:
            r = ranked[cond][i]
            m = {}
            for k in KS:
                s = score_query(rel[i], r[:k], k)
                m.update({f"recall@{k}": s.recall, f"mrr@{k}": s.mrr, f"ndcg@{k}": s.ndcg,
                          f"hn@{k}": len(set(r[:k]) & hn[i])})
            m["candidate_recall"] = len(rel[i] & set(r)) / len(rel[i])
            rows[cond][i] = m
    metric_names = list(rows["baseline"][ids_[0]])
    summary = {c: {m: round(float(np.mean([rows[c][i][m] for i in ids_])), 4) for m in metric_names} for c in CONDITIONS}
    for c in CONDITIONS:
        summary[c]["hn@5_total"] = sum(rows[c][i]["hn@5"] for i in ids_)
        summary[c]["hn@10_total"] = sum(rows[c][i]["hn@10"] for i in ids_)
        summary[c]["candidate_relevant_total"] = sum(len(rel[i] & set(ranked[c][i])) for i in ids_)
    changes = {}
    for c in CONDITIONS[1:]:
        changes[c] = {}
        for m in ("recall@10", "recall@5", "mrr@5", "mrr@10", "ndcg@5", "ndcg@10"):
            d = [rows[c][i][m] - rows["baseline"][i][m] for i in ids_]
            up = [i for i, x in zip(ids_, d) if x > 1e-12]
            dn = [i for i, x in zip(ids_, d) if x < -1e-12]
            changes[c][m] = {"delta": round(float(np.mean(d)), 4), "improved": up, "worsened": dn,
                             "sign_test_p": sign_test(len(up), len(dn)), "bootstrap95": bootstrap_ci(d)}
    rank_rows = []
    for i in ids_:
        for doc in sorted(rel[i]):
            row = {"query": i, "doc": doc}
            for c in CONDITIONS:
                r = ranked[c][i]
                row[c] = r.index(doc) + 1 if doc in r else None
            rank_rows.append(row)
    def moved(c, k):
        gained = [(r["query"], r["doc"]) for r in rank_rows if r[c] and r[c] <= k and not (r["baseline"] and r["baseline"] <= k)]
        lost = [(r["query"], r["doc"]) for r in rank_rows if r["baseline"] and r["baseline"] <= k and not (r[c] and r[c] <= k)]
        dropped = [(r["query"], r["doc"], r["baseline"], r[c]) for r in rank_rows
                   if r["baseline"] and r["baseline"] <= k and r[c] and r[c] > r["baseline"]]
        return {"gained": gained, "lost": lost, "rank_dropped_within_baseline_topk": dropped}
    movement = {c: {f"@{k}": moved(c, k) for k in KS} for c in CONDITIONS[1:]}
    missing = {c: {"not_in_candidates": [(r["query"], r["doc"]) for r in rank_rows if r[c] is None],
                   "in_candidates_outside_top10": [(r["query"], r["doc"], r[c]) for r in rank_rows if r[c] and r[c] > 10]}
               for c in CONDITIONS}
    identifier_ranks = [{"query": i, "identifiers": meta[i]["identifiers"], "doc": d,
                         **{c: (ranked[c][i].index(d) + 1 if d in ranked[c][i] else None) for c in CONDITIONS},
                         "relevant": d in rel[i]}
                        for i in ids_ for d in meta[i]["identifier_docs"]]
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "rules_sha256": args.sha256, "gold_sha256": sha256_file(args.gold), "split": "dev",
              "holdout_used": False, "offline_no_acl": True, "embedding_model": corpus.model_tag,
              "summary": summary, "changes": changes, "movement": movement, "missing": missing,
              "identifier_ranks": identifier_ranks, "query_meta": meta, "rank_rows": rank_rows,
              "per_query": {c: {i: {"top10": ranked[c][i][:10], **rows[c][i]} for i in ids_} for c in CONDITIONS}}
    write_report(args.out / "x3-eval.json", report)
    print(json.dumps({"summary": summary,
                      "deltas": {c: {m: v["delta"] for m, v in ch.items()} for c, ch in changes.items()},
                      "gained_lost@10": {c: (len(v["@10"]["gained"]), len(v["@10"]["lost"])) for c, v in movement.items()},
                      "gained_lost@5": {c: (len(v["@5"]["gained"]), len(v["@5"]["lost"])) for c, v in movement.items()}},
                     ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=Path("storage/rag/x3/rules.json"))
    for name in ("precheck", "run"):
        s = sub.add_parser(name)
        s.add_argument("--rules", type=Path, default=Path("storage/rag/x3/rules.json"))
        s.add_argument("--sha256", required=True)
        s.add_argument("--env-file", type=Path, required=True)
        s.add_argument("--gold", type=Path, required=True)
        if name == "run":
            s.add_argument("--cache", default="storage/hf_cache")
            s.add_argument("--out", type=Path, default=Path("storage/rag/x3"))
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "precheck": cmd_precheck, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
