"""X5 offline experiment: metadata contextual indexing (Gold dev 30 only). Separate path; nothing imports this.

  PYTHONPATH=ai;backend python -m rag_x5 freeze --out storage/rag/x5v2/config.json
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_x5 build --config ... --sha256 ... --env-file .env.rag-local
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_x5 run   --config ... --sha256 ... --env-file ... --gold <xlsx>

Pre-registered (x5-config-v2; frozen + hashed before building/evaluating; not changed after seeing results):
- X5-a search text per chunk (BM25 and dense both use it; original text/index_text untouched):
    [Document Context]
    Document Number: {document_number}
    Title: {title}
    Document Type: {document_type}
    (blank line)
    [Original Chunk]
    {index_text}
- X5-b = X5-a + "Section: {document_chunks.section_path}" after Document Type (line omitted when NULL).
- Metadata values come from the experiment DB (canonical fields) and are used only when equal to the xlsx 문서목록
  row (문서번호 / 문서명 / 문서유형); a mismatching value is omitted (counted), never inferred.
- Conditions: baseline (stored index, N=50), x4a (stored, N=100), x5a / x5b (X5 texts + X5 vectors, N=100).
  Document RRF k=60, equal weights, Scope ON, Top 10 primary / Top 5 secondary. Depth unit = chunks.
- X5 vectors: rag_step1 BgeM3 spec (pinned revision, CPU, batch 8, max_tokens 8192, L2-normalised float32), stored only
  under the X5 output directory. Control: 100 chunks (seed 0) of the ORIGINAL index_text re-embedded vs stored vectors.
Offline: allowed set = Scope mask (search ACL format TBD, offline_no_acl).
Known limitation: DOC-092 #7 and DOC-095 #7 contain a residual evaluation hint phrase (integrity check 2026-11-08).
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

CONFIG_VERSION = "x5-config-v2"
RRF_K, KS = 60, (5, 10)
CONDITIONS = {"baseline": {"depth": 50, "index": "stored"}, "x4a": {"depth": 100, "index": "stored"},
              "x5a": {"depth": 100, "index": "x5a"}, "x5b": {"depth": 100, "index": "x5b"}}
VARIANTS = ("x5a", "x5b")
XLSX_FIELDS = {"document_number": "문서번호", "title": "문서명", "document_type": "문서유형"}
CONTROL_SAMPLE, CONTROL_SEED = 100, 0
KNOWN_LIMITATION_DOCS = ("DOC-092", "DOC-095")


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def context_text(variant: str, meta: dict, section_path, index_text: str) -> str:
    lines = ["[Document Context]"]
    for label, field in (("Document Number", "document_number"), ("Title", "title"), ("Document Type", "document_type")):
        if meta.get(field):
            lines.append(f"{label}: {meta[field]}")
    if variant == "x5b" and section_path:
        lines.append(f"Section: {section_path}")
    return "\n".join(lines) + "\n\n[Original Chunk]\n" + index_text


def check_config(args):
    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    if cfg["config_version"] != CONFIG_VERSION or cfg["conditions"] != CONDITIONS:
        raise ValueError("code and frozen config differ")
    return cfg


def cmd_freeze(args):
    ex = {"document_number": "<document_number>", "title": "<title>", "document_type": "<document_type>"}
    cfg = {"config_version": CONFIG_VERSION, "conditions": CONDITIONS, "rrf_k": RRF_K, "weights": "equal",
           "depth_unit": "chunks", "xlsx_verified_fields": XLSX_FIELDS,
           "templates": {v: context_text(v, ex, "<section_path>", "<index_text>") for v in VARIANTS},
           "control": {"sample": CONTROL_SAMPLE, "seed": CONTROL_SEED},
           "embedding": "rag_step1.BgeM3 PINNED_REVISION, cpu, batch 8, max_tokens 8192, normalize, float32",
           "known_limitation": "DOC-092 #7 / DOC-095 #7 residual hint phrase; data unchanged",
           "excluded": ["Gold labels", "workbook evaluation columns", "approval_status", "version", "dates",
                        "evidence_type_code", "Action Item evidence_type_codes", "LLM context", "CODE_HINTS changes"],
           "supersedes": "storage/rag/x5/config.json (x5a-meta-context-v1; different definition, kept, unused)"}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(cfg, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    d = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{d}  {args.out.name}\n", encoding="utf-8")
    print(d)


def xlsx_catalog(xlsx: Path) -> dict:
    """xlsx 문서목록 sheet only (metadata catalog). Gold Set and other sheets are not read."""
    from openpyxl import load_workbook
    book = load_workbook(xlsx, read_only=True, data_only=True)
    rows = list(book["문서목록"].iter_rows(values_only=True))
    book.close()
    hi = next(i for i, r in enumerate(rows) if r and "문서ID" in [str(x) for x in r])
    hdr = [str(h) for h in rows[hi]]
    return {r[0]: dict(zip(hdr, r)) for r in rows[hi + 1:] if r and r[0]}


def data_version(corpus, docs) -> dict:
    pdfs = {p.name.split("_", 1)[0]: sha256_file(p) for p in Path("backend/dummy_data").glob("DOC-*.pdf")}
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    return {"git_head": head, "pdf_count": len(pdfs),
            "pdf_set_sha256": sha256_text("\n".join(f"{k} {v}" for k, v in sorted(pdfs.items()))),
            "db_sha_matches_pdf": all(docs[k]["sha256"] == pdfs.get(k) for k in docs),
            "xlsx_sha256": sha256_file(next(Path("backend/dummy_data").glob("*.xlsx"))),
            "stored_model_tag": corpus.model_tag, "chunks": len(corpus.chunks),
            "chunk_order_sha256": sha256_text("\n".join(f"{c.document.doc_key}#{c.chunk_index}" for c in corpus.chunks)),
            "stored_vectors_sha256": hashlib.sha256(np.ascontiguousarray(corpus.vectors).tobytes()).hexdigest(),
            "stored_index_text_sha256": sha256_text("\x1e".join(c.index_text for c in corpus.chunks))}


def load_all(url, embedder):
    from sqlalchemy import create_engine, text
    from rag_step2.corpus import load_corpus
    corpus = load_corpus(url, "structure", embedder.spec.model_tag)
    engine = create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
    with engine.connect() as c:
        docs = {r.doc_key: dict(r._mapping) for r in c.execute(text(
            "SELECT doc_key, document_number, title, document_type, sha256 FROM public.documents"))}
    engine.dispose()
    catalog = xlsx_catalog(next(Path("backend/dummy_data").glob("*.xlsx")))
    meta, omitted = {}, []
    for k, d in docs.items():
        meta[k] = {}
        for field, col in XLSX_FIELDS.items():
            if k in catalog and str(catalog[k][col]).strip() == str(d[field]).strip():
                meta[k][field] = d[field]
            else:
                omitted.append((k, field))
    texts = {v: [context_text(v, meta[ch.document.doc_key], ch.section_path, ch.index_text) for ch in corpus.chunks]
             for v in VARIANTS}
    return corpus, docs, meta, omitted, texts


def cmd_build(args):
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.pipeline import Profile, write_report
    from rag_step2.tokenizer import tokenize
    check_config(args)
    load_environment(args.env_file)
    embedder = BgeM3(PINNED_REVISION, "cpu", cache_folder=args.cache)
    corpus, docs, meta, omitted, texts = load_all(os.environ["RAG_STRUCTURE_DATABASE_URL"], embedder)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(CONTROL_SEED)
    sample = sorted(rng.choice(len(corpus.chunks), CONTROL_SAMPLE, replace=False).tolist())
    with Profile() as ctrl_prof:
        ctrl = embedder.encode([corpus.chunks[i].index_text for i in sample])
    cos = (ctrl * corpus.vectors[sample]).sum(axis=1)
    tok = lambda xs: [len(x) for x in embedder.model.tokenizer(xs, truncation=False, padding=False)["input_ids"]]
    orig_tokens = tok([c.index_text for c in corpus.chunks])
    variants = {}
    for v in VARIANTS:
        with Profile() as prof:
            vectors = embedder.encode(texts[v])
        np.save(out / f"{v}-vectors.npy", vectors)
        (out / f"{v}-texts.json").write_text(json.dumps(texts[v], ensure_ascii=False), encoding="utf-8")
        t = tok(texts[v])
        variants[v] = {"texts_sha256": sha256_file(out / f"{v}-texts.json"),
                       "vectors_sha256": sha256_file(out / f"{v}-vectors.npy"),
                       "model_tokens_mean": round(statistics.fmean(t), 1), "model_tokens_max": max(t),
                       "bm25_tokens_mean": round(statistics.fmean(len(tokenize(x)) for x in texts[v]), 1),
                       "embedding_profile": prof.result(),
                       "norm_min_max": [float(np.linalg.norm(vectors, axis=1).min()), float(np.linalg.norm(vectors, axis=1).max())]}
    manifest = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
                "data_version": data_version(corpus, docs), "embedding_spec": embedder.spec.__dict__,
                "runtime_model_tag": embedder.spec.model_tag, "metadata_omitted_xlsx_mismatch": omitted,
                "original_tokens": {"model_mean": round(statistics.fmean(orig_tokens), 1), "model_max": max(orig_tokens),
                                    "bm25_mean": round(statistics.fmean(len(tokenize(c.index_text)) for c in corpus.chunks), 1)},
                "variants": variants,
                "control": {"sample": CONTROL_SAMPLE, "seed": CONTROL_SEED, "cos_min": float(cos.min()),
                            "cos_p50": float(np.median(cos)), "cos_max": float(cos.max()), "profile": ctrl_prof.result()}}
    write_report(out / "manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=1, default=str))


def cmd_run(args):
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_step1.pipeline import write_report
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold
    from rag_fusion.__main__ import bootstrap_ci, dev_extra_labels, sign_test
    from rag_x4.__main__ import chunk_doc_list, fuse, latency
    check_config(args)
    load_environment(args.env_file)
    manifest = json.loads((args.out / "manifest.json").read_text(encoding="utf-8"))
    if manifest["config_sha256"] != args.sha256:
        raise ValueError("manifest built from another config")
    for v in VARIANTS:
        if sha256_file(args.out / f"{v}-texts.json") != manifest["variants"][v]["texts_sha256"] or \
                sha256_file(args.out / f"{v}-vectors.npy") != manifest["variants"][v]["vectors_sha256"]:
            raise ValueError(f"{v} index files do not match the manifest")
    gold = load_dev_gold(args.gold)
    queries = list(gold.queries)
    if any(q.split != "dev" for q in queries):
        raise ValueError("dev only")
    hard = dev_extra_labels(args.gold)
    from openpyxl import load_workbook
    book = load_workbook(args.gold, read_only=True, data_only=True)
    rws = book["Gold Set"].values
    hdr = next(rws)
    ix = {h: i for i, h in enumerate(hdr)}
    route = {r[ix["query_id"]]: r[ix["expected_route"]] for r in rws if any(r) and r[ix["split"]] == "dev"}
    book.close()
    embedder = BgeM3(PINNED_REVISION, "cpu", cache_folder=args.cache)
    corpus, docs, meta, omitted, texts = load_all(os.environ["RAG_STRUCTURE_DATABASE_URL"], embedder)
    if data_version(corpus, docs) != manifest["data_version"]:
        raise ValueError("data version changed since build")
    for v in VARIANTS:
        if json.loads((args.out / f"{v}-texts.json").read_text(encoding="utf-8")) != texts[v]:
            raise ValueError(f"{v} texts differ from a fresh rebuild")
    qvec = {q.query: embedder.encode([q.query])[0] for q in queries}
    retr, build_ms = {}, {}
    for name, bm25_texts, vec in (("stored", None, None),
                                  *((v, texts[v], np.load(args.out / f"{v}-vectors.npy")) for v in VARIANTS)):
        started = time.perf_counter()
        retr[name] = Retriever(corpus, lambda s: qvec[s], bm25_texts=bm25_texts, vectors=vec)
        build_ms[name] = round((time.perf_counter() - started) * 1000, 2)

    ranked = {c: {} for c in CONDITIONS}
    timing = {c: [] for c in CONDITIONS}
    lists_store = {c: {} for c in CONDITIONS}
    for q in queries:
        scope, _ = scope_from_gold(q.metadata_filters)
        for cond, spec in CONDITIONS.items():
            r = retr[spec["index"]]
            started = time.perf_counter()
            lists = {n: chunk_doc_list(r, q.query, n, scope, spec["depth"]) for n in ("bm25", "dense")}
            ranked[cond][q.query_id] = fuse(lists, ["bm25", "dense"])
            timing[cond].append((time.perf_counter() - started) * 1000)
            lists_store[cond][q.query_id] = {n: [k for k, _ in v] for n, v in lists.items()}
        base5 = [h.doc_key for h in retr["stored"].search(q.query, "hybrid_doc", scope, 5, 50)]
        if ranked["baseline"][q.query_id][:5] != base5:
            raise AssertionError(f"{q.query_id}: baseline Top 5 not reproduced")

    ids = [q.query_id for q in queries]
    rel = {q.query_id: set(q.relevant_documents) for q in queries}
    hn = {q.query_id: set(hard.get(q.query_id, [])) for q in queries}
    rows = {}
    for c in CONDITIONS:
        rows[c] = {}
        for i in ids:
            r = ranked[c][i]
            m = {}
            for k in KS:
                s = score_query(rel[i], r[:k], k)
                m.update({f"recall@{k}": s.recall, f"mrr@{k}": s.mrr, f"ndcg@{k}": s.ndcg,
                          f"hn@{k}": len(set(r[:k]) & hn[i])})
            m["candidate_recall"] = len(rel[i] & set(r)) / len(rel[i])
            rows[c][i] = m
    mnames = list(rows["baseline"][ids[0]])

    def summarise(subset):
        out = {}
        for c in CONDITIONS:
            out[c] = {m: round(float(np.mean([rows[c][i][m] for i in subset])), 4) for m in mnames}
            out[c]["candidate_recall_micro"] = round(sum(len(rel[i] & set(ranked[c][i])) for i in subset) /
                                                    sum(len(rel[i]) for i in subset), 4)
            out[c]["relevant_in_candidates"] = sum(len(rel[i] & set(ranked[c][i])) for i in subset)
            out[c]["relevant_total"] = sum(len(rel[i]) for i in subset)
            out[c]["recall@10_micro"] = round(sum(len(rel[i] & set(ranked[c][i][:10])) for i in subset) /
                                             sum(len(rel[i]) for i in subset), 4)
            out[c]["hn@5_total"] = sum(rows[c][i]["hn@5"] for i in subset)
            out[c]["hn@10_total"] = sum(rows[c][i]["hn@10"] for i in subset)
        return out
    clar = [i for i in ids if route.get(i) == "ASK_CLARIFICATION"]
    summary = summarise(ids)
    for c in CONDITIONS:
        summary[c]["latency"] = latency(timing[c])
    groups = {"ask_clarification": {"ids": clar, **summarise(clar)},
              "other": {"ids": [i for i in ids if i not in clar], **summarise([i for i in ids if i not in clar])}}
    rank_rows = [{"query": i, "doc": d, **{c: (ranked[c][i].index(d) + 1 if d in ranked[c][i] else None) for c in CONDITIONS},
                  **{f"{c}_{n}": (lists_store[c][i][n].index(d) + 1 if d in lists_store[c][i][n] else None)
                     for c in CONDITIONS for n in ("bm25", "dense")}} for i in ids for d in sorted(rel[i])]
    changes, movement = {}, {}
    for c, ref in (("x4a", "baseline"), ("x5a", "baseline"), ("x5b", "baseline"), ("x5a", "x4a"), ("x5b", "x4a"),
                   ("x5b", "x5a")):
        key = f"{c}_vs_{ref}"
        changes[key] = {}
        for m in ("recall@10", "recall@5", "mrr@10", "ndcg@10", "mrr@5", "ndcg@5"):
            d = [rows[c][i][m] - rows[ref][i][m] for i in ids]
            up = [i for i, x in zip(ids, d) if x > 1e-12]
            dn = [i for i, x in zip(ids, d) if x < -1e-12]
            changes[key][m] = {"delta": round(float(np.mean(d)), 4), "improved": up, "worsened": dn,
                               "sign_test_p": sign_test(len(up), len(dn)), "bootstrap95": bootstrap_ci(d)}
        movement[key] = {f"@{k}": {
            "gained": [(r["query"], r["doc"], r[ref], r[c]) for r in rank_rows if r[c] and r[c] <= k and not (r[ref] and r[ref] <= k)],
            "lost": [(r["query"], r["doc"], r[ref], r[c]) for r in rank_rows if r[ref] and r[ref] <= k and not (r[c] and r[c] <= k)]}
            for k in KS}
    known = {c: [{"query": i, "doc": d, "rank": ranked[c][i].index(d) + 1, "is_hard_negative": d in hn[i],
                  "is_relevant": d in rel[i]}
                 for i in ids for d in KNOWN_LIMITATION_DOCS if d in ranked[c][i]] for c in CONDITIONS}
    hn_rows = [{"query": i, "doc": d, **{c: (ranked[c][i].index(d) + 1 if d in ranked[c][i] else None) for c in CONDITIONS}}
               for i in ids for d in sorted(hn[i])]
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "data_version": manifest["data_version"], "manifest_variants": manifest["variants"],
              "control": manifest["control"], "metadata_omitted_xlsx_mismatch": omitted,
              "gold_sha256": sha256_file(args.gold), "split": "dev", "holdout_used": False, "offline_no_acl": True,
              "bm25_build_ms": build_ms, "summary": summary, "groups": groups, "changes": changes, "movement": movement,
              "rank_rows": rank_rows, "hn_rows": hn_rows, "known_limitation_docs": known,
              "per_query": {c: {i: {"top10": ranked[c][i][:10], **rows[c][i]} for i in ids} for c in CONDITIONS}}
    write_report(args.out / "x5-eval.json", report)
    print(json.dumps({c: {k: v for k, v in s.items() if k != "latency"} | {"p50_ms": s["latency"]["p50_ms"],
                      "p95_ms": s["latency"]["p95_ms"]} for c, s in summary.items()}, ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=Path("storage/rag/x5v2/config.json"))
    for name in ("build", "run"):
        s = sub.add_parser(name)
        s.add_argument("--config", type=Path, default=Path("storage/rag/x5v2/config.json"))
        s.add_argument("--sha256", required=True)
        s.add_argument("--env-file", type=Path, required=True)
        s.add_argument("--cache", default="storage/hf_cache")
        s.add_argument("--out", type=Path, default=Path("storage/rag/x5v2"))
        if name == "run":
            s.add_argument("--gold", type=Path, required=True)
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "build": cmd_build, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
