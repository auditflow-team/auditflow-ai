"""E14: approved Challenge Set v1.0 (13 questions) — B0 (RRF k=60) vs B3 (DBSF) exactly as experiment B (E13).

  $env:PYTHONPATH='ai;backend'
  python -m rag_gold_v2.challenge_eval freeze --out storage/rag/challenge-v1/config.json
  $env:HF_HUB_OFFLINE='1'
  python -m rag_gold_v2.challenge_eval run --sha256 <hex> --env-file <.env.rag-local> --gold <xlsx> --cache <hf hub> \
      --challenge <approved csv> --e13-dir <fusion worktree>/storage/rag/gold-v2/fusion --out storage/rag/challenge-v1

Pre-registered (nothing is tuned on Challenge results):
- B0 and B3 are computed by the unchanged experiment-B code (rag_gold_v2.fusion, sha256 pinned): same corpus, Scope
  mask, top-50 lists, candidate set C, raw-score imputation, DBSF (no clipping), w = 0.5, theta, tie rule.
- Reproduction gate BEFORE any Challenge metric: B0 and B3 rankings for Dev30 (both Scopes) must equal the stored
  E13 fusion-report.json rankings exactly, plus the E13 gates (C == B0 docs, imputation, finite). Only equality is
  recorded; Dev30 metrics are not re-reported. Holdout rows are never read (load_dev_gold skips them).
- Challenge labels are used verbatim from the approved CSV (13/13 APPROVED, reviewer bblue6, sha256 pinned):
  relevant_doc_ids, hard_negative_doc_ids, metadata_filters_draft -> Scope ON via rag_step2.scope.scope_from_gold.
  CH-03 relevant = DOC-071 only; DOC-072 is neither relevant nor HN.
- Metrics: recall/mrr/ndcg/hit @5 (also @10), hn_all@5, hn_above_first_relevant, per-question relevant ranks and
  Top5; documents ranked above the first relevant within Top5 are classified from the document master metadata.
- Development Challenge Set (13 questions): not an independent holdout; no significance claims.
Never: DB writes, re-indexing, re-embedding, Gold edits, Holdout rows, parameter changes, reranker, other arms.
"""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import time

import numpy as np

from rag_gold_v2.__main__ import DEPTH, EXPERIMENT, REFERENCE_PATH, ROOT, SCOPES, TorchEncoder, gpu_info, query_metrics, \
    sha256_file, write_json
from rag_gold_v2 import fusion as F

CONFIG_VERSION = "challenge-v1-e14-b0-b3"
ARMS = ("B0", "B3")
CHALLENGE_SHA256 = "5094c01124070474846e77d0db9b7863f28cd3ca8c98dd89dfde84d61e4bec01"
E13_CONFIG_SHA256 = "be16e2428d9ebbe67a233f7cd30e2877047ce74be9e2cf5c58026a5f120c0d50"
E13_REPORT_SHA256 = "4404424e14702639ac6d3234edf3222eec8a37e7ae73f17cd6973255b6729214"
FUSION_SHA256 = "be944f4010c6009f1afbbe27287458da641f6edfb7956f93678e02546bc6f986"
REVIEWER = "bblue6"
N_QUESTIONS = 13
CODE_FILES = ("ai/rag_gold_v2/challenge_eval.py", "ai/rag_gold_v2/fusion.py", "ai/rag_gold_v2/__main__.py")
METRICS = ("hit@5", "recall@5", "mrr@5", "ndcg@5", "hit@10", "recall@10", "mrr@10", "ndcg@10")
COMPARED = ("recall@5", "mrr@5", "ndcg@5", "hn_all@5", "hn_above_first_relevant")


# ---------- pure functions (unit-tested without DB/model) ----------

def split_ids(raw: str) -> list[str]:
    return sorted(p.strip() for p in str(raw or "").split("|") if p.strip())


def load_challenge(path: Path) -> list[dict]:
    """Approved rows only; any non-approved row, reviewer mismatch or label overlap stops the run."""
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    if len(rows) != N_QUESTIONS:
        raise ValueError(f"expected {N_QUESTIONS} rows, got {len(rows)}")
    out = []
    for r in rows:
        if r["review_status"] != "APPROVED" or r["reviewer"] != REVIEWER:
            raise ValueError(f"{r['candidate_id']}: not APPROVED by {REVIEWER}")
        rel, hn = split_ids(r["relevant_doc_ids"]), split_ids(r["hard_negative_doc_ids"])
        if not rel or set(rel) & set(hn):
            raise ValueError(f"{r['candidate_id']}: empty relevant or relevant/HN overlap")
        filters = tuple(sorted(json.loads(r["metadata_filters_draft"] or "{}").items()))
        out.append({"id": r["candidate_id"], "query": r["query"], "type": r["challenge_type"],
                    "query_type": r["query_type"], "relevant": rel, "hard_negatives": hn, "filters": filters,
                    "hn_reasons": r["hard_negative_reasons"]})
    ch03 = next(x for x in out if x["id"] == "CH-03")
    if ch03["relevant"] != ["DOC-071"] or "DOC-072" in ch03["hard_negatives"]:
        raise ValueError("CH-03 labels differ from the approved decision")
    return out


def rank_b0_b3(retriever, query: str, qv, scope, doc_of, doc_positions, tokenize) -> tuple[dict, dict, list[str]]:
    """Exactly the E13 shared computation for B0 and B3 (rag_gold_v2.fusion.cmd_run), returning
    ({arm: ranking}, diagnostics, gate violations)."""
    b0 = [d for d, _, _ in F.list_documents(retriever.rank_chunks(query, "hybrid_doc", scope, DEPTH), doc_of)]
    allowed = retriever.allowed(scope)
    full = {"bm25": retriever.bm25.scores(tokenize(query)),
            "dense": retriever.vectors @ np.asarray(qv, dtype=np.float32).reshape(-1)}
    lists = {r: F.list_documents(retriever.rank_chunks(query, r, scope, DEPTH), doc_of) for r in F.RETRIEVERS}
    in_list = {r: {d for d, _, _ in lists[r]} for r in F.RETRIEVERS}
    candidates = sorted(in_list["bm25"] | in_list["dense"])
    allowed_docs = [d for d, pos in doc_positions.items() if allowed[pos].all()]
    raw_all = {r: {d: float(full[r][doc_positions[d]].max()) for d in allowed_docs} for r in F.RETRIEVERS}
    raw = {r: {d: raw_all[r][d] for d in candidates} for r in F.RETRIEVERS}
    best = F.best_rank_position(lists)
    bad = []
    if set(b0) != set(candidates):
        bad.append("candidate set differs from B0 documents")
    bad += F.imputation_violations(raw, lists)
    sc = F.arm_scores("B3", candidates, raw, in_list)
    if not all(np.isfinite([v[k] for v in sc.values() for k in ("n_bm25", "n_dense", "fused")])):
        bad.append("non-finite normalized score")
    b3 = F.order_documents({d: v["fused"] for d, v in sc.items()}, best)
    list_rank = {r: {d: i + 1 for i, (d, _, _) in enumerate(lists[r])} for r in F.RETRIEVERS}
    diag = {"b3": sc, "raw": raw_all, "list_rank": list_rank, "candidates": candidates,
            "bm_docs": [d for d, _, _ in lists["bm25"]], "de_docs": [d for d, _, _ in lists["dense"]]}
    return {"B0": b0, "B3": b3}, diag, bad


def classify(doc: str, relevant: list[str], meta: dict) -> list[str]:
    """Why a non-relevant document ranked above the first relevant is a confusion (document master metadata)."""
    m, rels = meta[doc], [meta[r] for r in relevant]
    tags = []
    if any(m["number"] == r["number"] and m["version"] != r["version"] for r in rels):
        tags.append("버전")
    if any((m["lot"], m["change"], m["product"]) != (r["lot"], r["change"], r["product"]) and m["type"] != "SOP"
           and r["type"] != "SOP" for r in rels):
        tags.append("Lot·변경·제품")
    if m["type"] == "SOP" and all(r["type"] != "SOP" for r in rels):
        tags.append("공통 SOP")
    if m["type"] != "SOP" and all(r["type"] == "SOP" for r in rels):
        tags.append("개별 기록(SOP 요청)")
    if m["approval"] not in ("승인",):
        tags.append(f"상태:{m['approval']}")
    return tags or ["기타"]


def above_first_relevant(ranking: list[str], relevant: list[str], k: int = 5) -> list[str]:
    top = ranking[:k]
    rel = set(relevant)
    first = next((i for i, d in enumerate(top) if d in rel), len(top))
    return top[:first]


def code_hashes() -> dict:
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in CODE_FILES}


def frozen_config() -> dict:
    return {"version": CONFIG_VERSION, "code_sha256": code_hashes(), "fusion_sha256_expected": FUSION_SHA256,
            "e13_config_sha256": E13_CONFIG_SHA256, "e13_report_sha256": E13_REPORT_SHA256,
            "challenge_csv_sha256": CHALLENGE_SHA256, "reviewer": REVIEWER, "n_questions": N_QUESTIONS,
            "arms": {"B0": "E0 hybrid_doc document RRF k=60", "B3": "DBSF over C with real scores, no clipping"},
            "weight_dense": F.WEIGHT_DENSE, "depth": DEPTH, "scopes": list(SCOPES), "experiment": EXPERIMENT,
            "scope_on": "approved metadata_filters_draft -> rag_step2.scope.scope_from_gold",
            "gate": "Dev30 B0 and B3 rankings == stored E13 rankings (both Scopes) + E13 gates, before Challenge",
            "metrics": list(METRICS) + ["hn_all@5", "hn_above_first_relevant", "relevant ranks", "top5"],
            "set_status": "development Challenge Set (approved v1.0); not an independent holdout",
            "not_used": ["Holdout18", "other arms", "parameter changes", "reranker", "DB writes", "re-embedding"],
            "acl": "not verified (offline_no_acl)"}


# ---------- run ----------

def cmd_freeze(args):
    if args.out.exists():
        raise FileExistsError(f"{args.out} exists; a frozen config is never rewritten")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(frozen_config(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    print(digest)


def doc_master(xlsx: Path) -> dict:
    """Sheet 문서목록 only (document metadata); the Gold Set sheet is not read here."""
    from openpyxl import load_workbook
    book = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        rows = list(book["문서목록"].values)
    finally:
        book.close()
    hi = next(i for i, r in enumerate(rows) if r and r[0] == "문서ID")
    h = rows[hi]
    ix = {k: h.index(k) for k in ("문서번호", "문서명", "문서유형", "버전", "승인상태", "제품ID", "Lot ID", "변경번호")}
    return {r[0]: {"number": r[ix["문서번호"]], "title": r[ix["문서명"]], "type": r[ix["문서유형"]], "version": r[ix["버전"]],
                   "approval": r[ix["승인상태"]], "product": r[ix["제품ID"]], "lot": r[ix["Lot ID"]],
                   "change": r[ix["변경번호"]]}
            for r in rows[hi + 1:] if r and str(r[0]).startswith("DOC-")}


def cmd_run(args):
    t0 = time.perf_counter()
    power = [F.power_status() | {"at": "start"}]
    if power[0]["ac_online"] is not True:
        raise SystemExit(f"STOP: not on AC power ({power[0]})")
    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    if json.loads(args.config.read_text(encoding="utf-8")) != json.loads(json.dumps(frozen_config(), sort_keys=True)):
        raise ValueError("code differs from the frozen config")
    if code_hashes()["ai/rag_gold_v2/fusion.py"] != FUSION_SHA256:
        raise ValueError("fusion.py differs from experiment B")
    e13_cfg, e13_rep = args.e13_dir / "config.json", args.e13_dir / "fusion-report.json"
    if sha256_file(e13_cfg) != E13_CONFIG_SHA256 or sha256_file(e13_rep) != E13_REPORT_SHA256:
        raise ValueError("experiment B config/report differ from the recorded hashes")
    e13_frozen = json.loads(e13_cfg.read_text(encoding="utf-8"))
    if e13_frozen["code_sha256"] != {f: code_hashes()[f] for f in F.CODE_FILES}:
        raise ValueError("fusion.py/__main__.py differ from the experiment B frozen config")
    if sha256_file(args.challenge) != CHALLENGE_SHA256:
        raise ValueError("Challenge CSV differs from the approved v1.0")
    for name in ("challenge-report.json", "challenge-gate-failed.json"):
        if (args.out / name).exists():
            raise FileExistsError(f"{args.out / name} exists; refusing to overwrite")
    challenge = load_challenge(args.challenge)
    e13 = json.loads(e13_rep.read_text(encoding="utf-8"))
    reference = json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))

    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_service.compat import CorpusConfig, check_compatibility
    from rag_step2.corpus import load_corpus
    from rag_step2.retriever import Retriever
    from rag_step2.scope import UNRESTRICTED, scope_from_gold
    from rag_step2.tokenizer import tokenize
    import torch

    load_environment(args.env_file)
    gold_sha = sha256_file(args.gold)
    if gold_sha != reference["gold_sha256"] or gold_sha != e13["gold_sha256"]:
        raise ValueError("document/Gold xlsx differs from the E0/E13 reference")
    dev = list(load_dev_gold(args.gold).queries)      # holdout rows are skipped by the loader
    if len(dev) != 30 or set(e13["per_query"]) != {q.query_id for q in dev}:
        raise ValueError("Dev30 set differs from E13")
    meta = doc_master(args.gold)
    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    if device != e13["device"]:
        raise ValueError(f"device {device} differs from E13 ({e13['device']})")
    encoder = TorchEncoder(PINNED_REVISION, device, args.cache)
    cc = CorpusConfig(reference["corpus"]["model_tag"], "structure-v1-800")
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], EXPERIMENT, cc.model_tag)
    compat = check_compatibility(cc, encoder, corpus)
    chunks = corpus.chunks
    doc_of = lambda p: chunks[p].document.doc_key  # noqa: E731
    doc_positions = {}
    for p, ch in enumerate(chunks):
        doc_positions.setdefault(ch.document.doc_key, []).append(p)
    doc_positions = {d: np.array(v) for d, v in doc_positions.items()}
    docs = {ch.document.doc_key: ch.document for ch in chunks}
    corpus_fp = {"chunks": len(chunks), "documents": len(docs), "model_tag": cc.model_tag,
                 "doc_versions_sha256": hashlib.sha256(json.dumps(sorted((d, x.ref.version, x.ref.sha256) for d, x in docs.items()))
                                                       .encode()).hexdigest()}
    missing = sorted({d for c in challenge for d in c["relevant"] + c["hard_negatives"]} - set(docs) - set())
    missing += sorted({d for c in challenge for d in c["relevant"] + c["hard_negatives"]} - set(meta))
    if missing:
        raise SystemExit(f"STOP: label documents missing from corpus/master: {missing}")

    texts = [q.query for q in dev] + [c["query"] for c in challenge]
    qvec, enc_ms = {}, {}
    for t in texts:
        if device == "cuda":
            torch.cuda.synchronize()
        s0 = time.perf_counter()
        qvec[t] = encoder.encode_query(t)
        if device == "cuda":
            torch.cuda.synchronize()
        enc_ms[t] = (time.perf_counter() - s0) * 1000
    gpu_peak = torch.cuda.max_memory_allocated() // 2**20 if device == "cuda" else None
    retriever = Retriever(corpus, lambda s: qvec[s])

    # ---- reproduction gate on Dev30 (rankings only)
    gate_bad, compared = [], 0
    for q in dev:
        gscope, _ = scope_from_gold(q.metadata_filters)
        for s in SCOPES:
            scope = UNRESTRICTED if s == "off" else gscope
            rankings, _, bad = rank_b0_b3(retriever, q.query, qvec[q.query], scope, doc_of, doc_positions, tokenize)
            gate_bad += [f"dev {q.query_id}/{s}: {x}" for x in bad]
            for arm in ARMS:
                compared += 1
                if rankings[arm] != e13["per_query"][q.query_id][s][arm]["ranking"]:
                    gate_bad.append(f"dev {q.query_id}/{s}/{arm}: ranking differs from E13")
    power.append(F.power_status() | {"at": "after Dev30 gate"})
    if gate_bad:
        write_json(args.out / "challenge-gate-failed.json", {"violations": gate_bad[:200], "power": power})
        raise SystemExit(f"STOP: reproduction gate failed ({len(gate_bad)})")

    # ---- Challenge evaluation
    per_query, lat = {}, {s: [] for s in SCOPES}
    for c in challenge:
        gscope, excluded = scope_from_gold(c["filters"])
        rel, hn = c["relevant"], c["hard_negatives"]
        tags = {**{d: "HN" for d in hn}, **{d: "RELEVANT" for d in rel}}
        hn_scope = sorted(h for h in hn if gscope.allows(docs[h]))
        entry = {"query": c["query"], "challenge_type": c["type"], "query_type": c["query_type"], "relevant": rel,
                 "hard_negatives": hn, "hn_scope": hn_scope, "scope_on": gscope.as_dict(),
                 "scope_keys_not_applied": list(excluded), "encode_ms": round(enc_ms[c["query"]], 4)}
        for s in SCOPES:
            scope = UNRESTRICTED if s == "off" else gscope
            s0 = time.perf_counter()
            rankings, diag, bad = rank_b0_b3(retriever, c["query"], qvec[c["query"]], scope, doc_of, doc_positions, tokenize)
            lat[s].append((time.perf_counter() - s0) * 1000)
            if bad:
                write_json(args.out / "challenge-gate-failed.json", {"violations": [f"{c['id']}/{s}: {x}" for x in bad],
                                                                    "power": power})
                raise SystemExit(f"STOP: E13 invariant failed on {c['id']}/{s}")
            entry[s] = {}
            for arm, ranking in rankings.items():
                m = query_metrics(ranking, rel, hn, hn_scope, diag["bm_docs"], diag["de_docs"])
                m["hn_above_first_relevant"] = F.hn_above_first_relevant(ranking, rel, hn)
                m["hn_margin"] = F.hn_margin(ranking, rel, hn)
                m["top5"] = [{"doc": d, "tag": tags.get(d, ""), "number": meta[d]["number"], "version": meta[d]["version"],
                              "lot": meta[d]["lot"], "type": meta[d]["type"]} for d in ranking[:5]]
                m["above_first_relevant_top5"] = [{"doc": d, "tag": tags.get(d, "UNLABELED"),
                                                   "confusion": classify(d, rel, meta)}
                                                  for d in above_first_relevant(ranking, rel)]
                m.pop("failures", None)
                m["ranking"] = ranking
                entry[s][arm] = m
            watch = set(rel) | set(hn) | {d for r in rankings.values() for d in r[:5]}
            entry[s]["diagnostics"] = {
                d: {"tag": tags.get(d, ""), "raw_bm25": diag["raw"]["bm25"].get(d), "raw_dense": diag["raw"]["dense"].get(d),
                    "list_rank_bm25": diag["list_rank"]["bm25"].get(d), "list_rank_dense": diag["list_rank"]["dense"].get(d),
                    "b3": {k: round(v, 6) for k, v in diag["b3"][d].items()} if d in diag["b3"] else None,
                    "rank_b0": rankings["B0"].index(d) + 1 if d in rankings["B0"] else None,
                    "rank_b3": rankings["B3"].index(d) + 1 if d in rankings["B3"] else None}
                for d in sorted(watch)}
        per_query[c["id"]] = entry
    power.append(F.power_status() | {"at": "end"})

    ids = list(per_query)
    summary = {}
    for s in SCOPES:
        cells = {}
        for arm in ARMS:
            rows = [per_query[i][s][arm] for i in ids]
            cells[arm] = {m: round(statistics.fmean(r[m] for r in rows), 4) for m in METRICS} | {
                "hn_all@5_total": sum(r["hn_all@5"] for r in rows),
                "hn_above_first_relevant_total": sum(r["hn_above_first_relevant"] for r in rows),
                "nonrelevant_above_first_relevant_top5_total": sum(len(r["above_first_relevant_top5"]) for r in rows)}
        base = {i: per_query[i][s]["B0"] for i in ids}
        other = {i: per_query[i][s]["B3"] for i in ids}
        pair = {m: F.paired_compare(base, other, ids, m) for m in COMPARED}
        changed = {i: {"relevant_ranks": [base[i]["relevant_fused_ranks"], other[i]["relevant_fused_ranks"]],
                       "top5_moves": F.top_k_moves(base[i]["ranking"], other[i]["ranking"],
                                                   {**{d: "HN" for d in per_query[i]["hard_negatives"]},
                                                    **{d: "RELEVANT" for d in per_query[i]["relevant"]}})}
                   for i in ids if base[i]["ranking"][:5] != other[i]["ranking"][:5]}
        summary[s] = {"metrics": cells, "b0_to_b3": pair, "top5_changed": changed,
                      "latency_b0_b3_ms": F.latency_stats(lat[s])}
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "code_sha256": code_hashes(), "challenge_csv_sha256": CHALLENGE_SHA256, "gold_xlsx_sha256": gold_sha,
              "e13_config_sha256": E13_CONFIG_SHA256, "e13_report_sha256": E13_REPORT_SHA256, "corpus": corpus_fp,
              "set_status": "development Challenge Set v1.0 (13 approved questions); not an independent holdout",
              "holdout_used": False, "db_writes": False, "reindexed": False, "re_embedded": False, "acl_verified": False,
              "gate": {"dev30_rankings_compared": compared, "dev30_reproduced": True, "violations": 0},
              "device": device, "gpu": gpu_info(), "gpu_peak_allocated_mib": gpu_peak, "python": platform.python_version(),
              "compat_min_cosine": compat.min_cosine, "running_model_tag": encoder.spec.model_tag,
              "power": power, "latency_valid_for_judgement": F.latency_valid(power), "summary": summary,
              "per_query": per_query, "total_s": round(time.perf_counter() - t0, 3)}
    write_json(args.out / "challenge-report.json", report)
    print(json.dumps({"gate": report["gate"], "metrics": {s: summary[s]["metrics"] for s in SCOPES},
                      "power": power, "gpu_peak_allocated_mib": gpu_peak, "total_s": report["total_s"]},
                     ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=ROOT / "storage/rag/challenge-v1/config.json")
    r = sub.add_parser("run")
    r.add_argument("--config", type=Path, default=ROOT / "storage/rag/challenge-v1/config.json")
    r.add_argument("--sha256", required=True)
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--gold", type=Path, required=True)
    r.add_argument("--cache", required=True)
    r.add_argument("--challenge", type=Path, required=True)
    r.add_argument("--e13-dir", type=Path, required=True)
    r.add_argument("--device", choices=("cpu", "cuda"))
    r.add_argument("--out", type=Path, default=ROOT / "storage/rag/challenge-v1")
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
