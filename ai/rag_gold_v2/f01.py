"""E17 (exploratory, post-hoc): reproduce and analyse Qwen3-Embedding-0.6B fp32 + DBSF (no CE) vs BGE-M3 + RRF (no CE).

  $env:PYTHONPATH='ai;backend'; $env:HF_HUB_OFFLINE='1'
  python -m rag_gold_v2.f01 freeze --out storage/rag/exp-f01/config.json
  python -m rag_gold_v2.f01 run --sha256 <cfg> --env-file <env> --gold <xlsx> --cache <hub> --challenge <csv> \
      --ce5-report <ce5-report.json> --expc-dir <exp-c dir> --out storage/rag/exp-f01

This combination was found AFTER looking at the E16 (CE5) results; it is exploratory. Reproducing it on the same
development sets (Dev30, Challenge v1.0) is not an independent validation.
Arms (no parameter is chosen here; all are the frozen E13/E15/E16 implementations):
  F0  BGE-M3 + RRF k=60 (E0/B0/C0/E16-A), no CE            -> gate: == E16 A.base rankings
  F1  Qwen3-Emb fp32 (stored C1 vectors) + DBSF (B3), no CE -> gate: == E16 E.base rankings
  R1  Qwen3-Emb + RRF (reference, = E15 C1 / E16 D.base)    -> gate: == E16 D.base rankings
  R2  BGE-M3 + DBSF (reference, = E13/E14 B3 / E16 C.base)  -> gate: == E16 C.base rankings
Query encoding on CUDA fp32 only (no CPU fallback), BGE-M3 then Qwen, released in between; same preflight as E16.
Warnings: relevant missing from Top5; same document number with another version in Top5; other Lot/change/product record
or common SOP / individual record (SOP request) above the first relevant (document master metadata).
Diagnostics: per question/Scope, the relevant/HN/Top5 documents' list membership (single-list), raw scores, DBSF
normalized scores and fused score, and each retriever's candidate score distribution (mean, sd, max z).
Never: Holdout18, DB writes, re-embedding, parameter changes, CE, production changes.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import statistics
import time

import numpy as np

from rag_gold_v2.__main__ import DEPTH, ROOT, SCOPES, TorchEncoder, gpu_info, query_metrics, sha256_file, write_json
from rag_gold_v2 import ce5 as C5
from rag_gold_v2 import exp_c as XC
from rag_gold_v2 import fusion as F
from rag_gold_v2.challenge_eval import classify, doc_master, load_challenge

CONFIG_VERSION = "exp-f01-e17-exploratory-v1"
ARMS = {"F0": ("bge", "B0"), "F1": ("qwen", "B3"), "R1": ("qwen", "B0"), "R2": ("bge", "B3")}
CE5_ARM = {"F0": "A", "F1": "E", "R1": "D", "R2": "C"}
PAIRS = (("F0", "F1"), ("R1", "F1"), ("R2", "F1"), ("F0", "R2"), ("F0", "R1"))
FOCUS = ("G030", "G011", "CH-04", "CH-06", "CH-08", "CH-09")
CE5_REPORT_SHA256 = "5aab5163ec808f5ac98512195353ebe5e5d19e5ac62aa861bb8d3c60c493a449"
CE5_CONFIG_SHA256 = "f497385de79a26d37ede104ecbcfc1c239c75cee9dd37275f76e31dd2a71e056"
CODE_FILES = ("ai/rag_gold_v2/f01.py", "ai/rag_gold_v2/ce5.py") + tuple(C5.PINNED_CODE)
PINNED = dict(C5.PINNED_CODE, **{"ai/rag_gold_v2/ce5.py": "7539101f6d75a1242e2f17e5669a0b6380cce06b19931f1840b7f558298bbb40"})
METRICS = ("hit@5", "recall@5", "mrr@5", "ndcg@5", "recall@10", "mrr@10", "ndcg@10")
COMPARED = ("recall@5", "recall@10", "mrr@5", "ndcg@5", "hn_all@5", "hn_above_first_relevant")


# ---------- pure functions ----------

def warnings_for(ranking: list[str], relevant: list[str], meta: dict, k: int = 5) -> list[dict]:
    """Risk flags on the Top-k (document master metadata; never used for ranking)."""
    top, rel = ranking[:k], set(relevant)
    first = next((i for i, d in enumerate(top) if d in rel), len(top))
    out = [{"type": "RELEVANT_MISSING_TOP5", "doc": d,
            "rank": ranking.index(d) + 1 if d in ranking else None} for d in sorted(rel) if d not in top]
    rel_meta = [meta[r] for r in relevant]
    for i, d in enumerate(top):
        if d in rel:
            continue
        m = meta[d]
        if any(m["number"] == r["number"] and m["version"] != r["version"] for r in rel_meta):
            out.append({"type": "OTHER_VERSION_IN_TOP5", "doc": d, "rank": i + 1, "above_relevant": i < first})
        if i < first:
            tags = classify(d, relevant, meta)
            for t, w in (("Lot·변경·제품", "OTHER_LOT_ABOVE_RELEVANT"), ("공통 SOP", "COMMON_SOP_ABOVE_RELEVANT"),
                         ("개별 기록(SOP 요청)", "RECORD_ABOVE_REQUESTED_SOP")):
                if t in tags:
                    out.append({"type": w, "doc": d, "rank": i + 1, "above_relevant": True})
    return out


def distribution(values) -> dict:
    x = np.asarray(list(values), dtype=np.float64)
    if x.size == 0:
        return {"n": 0}
    sd = float(x.std())
    return {"n": int(x.size), "mean": round(float(x.mean()), 6), "sd": round(sd, 6), "max": round(float(x.max()), 6),
            "max_z": round(float((x.max() - x.mean()) / sd), 4) if sd > 0 else None}


def membership(doc: str, in_list: dict) -> str:
    b, d = doc in in_list["bm25"], doc in in_list["dense"]
    return "both" if b and d else "bm25_only" if b else "dense_only" if d else "neither"


def code_hashes() -> dict:
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in CODE_FILES}


def frozen_config() -> dict:
    return {"version": CONFIG_VERSION, "status": "exploratory, post-hoc (found after E16 results); development sets only",
            "code_sha256": code_hashes(), "pinned_code_sha256": PINNED,
            "arms": {a: {"dense": d, "fusion": "RRF k=60" if f == "B0" else "DBSF (E13 B3, w=0.5, no clipping)", "ce": False}
                     for a, (d, f) in ARMS.items()},
            "gates": {a: f"rankings == E16 {CE5_ARM[a]}.base (Dev30 + Challenge, OFF/ON)" for a in ARMS},
            "inputs_sha256": {"ce5_report": CE5_REPORT_SHA256, "ce5_config": CE5_CONFIG_SHA256,
                              "c1_vectors_file": C5.INPUTS["c1_vectors_file"], "challenge_csv": C5.INPUTS["challenge_csv"]},
            "gpu_policy": {"cuda_only": True, "cpu_fallback": False, "sequential_loading": True},
            "pairs": [list(p) for p in PAIRS], "focus": list(FOCUS), "depth": DEPTH,
            "not_used": ["Holdout18", "parameter search", "CE", "re-embedding", "DB writes", "production changes"],
            "claim_policy": "no independent-validation claim from this run"}


# ---------- run ----------

def cmd_freeze(args):
    if args.out.exists():
        raise FileExistsError(f"{args.out} exists; a frozen config is never rewritten")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(frozen_config(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    print(digest)


def cmd_run(args):
    t_start = time.perf_counter()
    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    if json.loads(args.config.read_text(encoding="utf-8")) != json.loads(json.dumps(frozen_config(), sort_keys=True)):
        raise ValueError("code differs from the frozen config")
    if any(code_hashes()[f] != h for f, h in PINNED.items()):
        raise ValueError("a pinned experiment file differs")
    c1 = args.expc_dir / "C1-vectors.npy"
    if sha256_file(args.ce5_report) != CE5_REPORT_SHA256 or sha256_file(c1) != C5.INPUTS["c1_vectors_file"] \
            or sha256_file(args.challenge) != C5.INPUTS["challenge_csv"]:
        raise ValueError("input files differ from the recorded hashes")
    for name in ("f01-report.json", "f01-gate-failed.json"):
        if (args.out / name).exists():
            raise FileExistsError(f"{args.out / name} exists; refusing to overwrite")
    XC.verify_model_files(args.cache)
    import torch
    if not torch.cuda.is_available():
        raise C5.Stop("STOP: CUDA not available (no CPU fallback)")
    from rag_step1.embedding import PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_service.compat import CorpusConfig, check_compatibility
    from rag_step2.retriever import Retriever
    from rag_step2.scope import UNRESTRICTED, scope_from_gold
    from rag_step2.tokenizer import tokenize
    from rag_gold_v2.__main__ import dev_hard_negatives
    from rag_gold_v2.challenge_eval import rank_b0_b3

    log, stages = [], []
    corpus, docs, fp, dv, reference = XC.load_read_only_corpus(args.env_file)
    if sha256_file(args.gold) != reference["gold_sha256"]:
        raise ValueError("Gold xlsx differs from the E0 reference")
    hard = dev_hard_negatives(args.gold)
    sets = {"dev30": [{"id": q.query_id, "query": q.query, "relevant": sorted(q.relevant_documents),
                       "hard_negatives": hard[q.query_id], "filters": q.metadata_filters}
                      for q in load_dev_gold(args.gold).queries],
            "challenge": load_challenge(args.challenge)}
    meta = doc_master(args.gold)
    chunks = corpus.chunks
    doc_of = lambda p: chunks[p].document.doc_key  # noqa: E731
    doc_positions = {}
    for p, ch in enumerate(chunks):
        doc_positions.setdefault(ch.document.doc_key, []).append(p)
    doc_positions = {d: np.array(v) for d, v in doc_positions.items()}
    qvec_c1 = np.load(c1)
    m = json.loads((args.expc_dir / "C1-vectors.meta.json").read_text(encoding="utf-8"))
    vbad = XC.meta_problems(m, "C1", qvec_c1, fp, dv) + XC.vector_problems(qvec_c1, len(chunks))
    if vbad:
        write_json(args.out / "f01-gate-failed.json", {"kind": "C1 vectors", "detail": vbad})
        raise C5.Stop("STOP: C1 vector file check failed")
    texts = [q["query"] for rows in sets.values() for q in rows]
    try:
        C5.preflight("bge", log)
        bge = TorchEncoder(PINNED_REVISION, "cuda", args.cache)
        compat = check_compatibility(CorpusConfig(reference["corpus"]["model_tag"], "structure-v1-800"), bge, corpus)
        qv_bge, st = C5.encode_all("bge-m3 query (cuda fp32)", bge.encode_query, texts)
        stages.append(st)
        del bge
        C5.release()
        C5.preflight("qwen", log)
        qwen = XC.QwenEncoder("C1", args.cache)
        qv_qwen, st = C5.encode_all("qwen3-embedding query (cuda fp32)", qwen.encode_query, texts)
        stages.append(st)
        del qwen
        C5.release()
    except torch.cuda.OutOfMemoryError as exc:
        write_json(args.out / "f01-gate-failed.json", {"kind": "CUDA OOM", "detail": str(exc), "preflight": log})
        raise C5.Stop("STOP: CUDA out of memory")
    retr = {"bge": Retriever(corpus, lambda s: qv_bge[s]), "qwen": Retriever(corpus, lambda s: qv_qwen[s], vectors=qvec_c1)}
    qvecs = {"bge": qv_bge, "qwen": qv_qwen}
    ce5 = json.loads(args.ce5_report.read_text(encoding="utf-8"))

    rankings, diags, gate = {}, {}, []
    for set_name, rows in sets.items():
        for q in rows:
            gscope = scope_from_gold(q["filters"])[0]
            for s in SCOPES:
                scope = UNRESTRICTED if s == "off" else gscope
                for dense in ("bge", "qwen"):
                    rk, diag, bad = rank_b0_b3(retr[dense], q["query"], qvecs[dense][q["query"]], scope, doc_of,
                                               doc_positions, tokenize)
                    gate += [f"{set_name} {q['id']}/{s}/{dense}: {b}" for b in bad]
                    diags[(set_name, q["id"], s, dense)] = diag
                    for arm, (d, key) in ARMS.items():
                        if d == dense:
                            rankings[(set_name, q["id"], s, arm)] = rk[key]
                for arm in ARMS:
                    want = ce5["per_query"][set_name][q["id"]][s][CE5_ARM[arm]]["base"]["ranking"]
                    if rankings[(set_name, q["id"], s, arm)] != want:
                        gate.append(f"{set_name} {q['id']}/{s}: {arm} != E16 {CE5_ARM[arm]}.base")
    if gate:
        write_json(args.out / "f01-gate-failed.json", {"kind": "reproduction", "detail": gate, "preflight": log})
        raise C5.Stop(f"STOP: reproduction gate failed ({len(gate)})")

    per_query = {}
    for set_name, rows in sets.items():
        per_query[set_name] = {}
        for q in rows:
            gscope = scope_from_gold(q["filters"])[0]
            rel, hn = q["relevant"], q["hard_negatives"]
            hn_scope = sorted(h for h in hn if gscope.allows(docs[h]))
            tags = {**{d: "HN" for d in hn}, **{d: "RELEVANT" for d in rel}}
            entry = {"query": q["query"], "relevant": rel, "hard_negatives": hn, "hn_in_scope_on": hn_scope}
            for s in SCOPES:
                entry[s] = {}
                for arm, (dense, key) in ARMS.items():
                    d = diags[(set_name, q["id"], s, dense)]
                    ranking = rankings[(set_name, q["id"], s, arm)]
                    mm = query_metrics(ranking, rel, hn, hn_scope, d["bm_docs"], d["de_docs"])
                    mm.pop("failures", None)
                    mm["hn_above_first_relevant"] = F.hn_above_first_relevant(ranking, rel, hn)
                    mm["top5"] = [f"{x}{'*' if tags.get(x) == 'RELEVANT' else ('!' if tags.get(x) == 'HN' else '')}"
                                  for x in ranking[:5]]
                    mm["warnings"] = warnings_for(ranking, rel, meta)
                    mm["ranking"] = ranking
                    entry[s][arm] = mm
                for dense in ("bge", "qwen"):
                    d = diags[(set_name, q["id"], s, dense)]
                    in_list = {"bm25": set(d["bm_docs"]), "dense": set(d["de_docs"])}
                    watch = set(rel) | set(hn) | {x for arm, (dd, _) in ARMS.items() if dd == dense
                                                  for x in rankings[(set_name, q["id"], s, arm)][:5]}
                    entry[s][f"diag_{dense}"] = {
                        "candidates": len(d["candidates"]),
                        "dist": {r: distribution(d["raw"][r][c] for c in d["candidates"]) for r in F.RETRIEVERS},
                        "docs": {x: {"tag": tags.get(x, ""), "membership": membership(x, in_list),
                                     "list_rank_bm25": d["list_rank"]["bm25"].get(x), "list_rank_dense": d["list_rank"]["dense"].get(x),
                                     "raw_bm25": round(d["raw"]["bm25"][x], 6) if x in d["raw"]["bm25"] else None,
                                     "raw_dense": round(d["raw"]["dense"][x], 6) if x in d["raw"]["dense"] else None,
                                     "dbsf": {k: round(v, 6) for k, v in d["b3"][x].items()} if x in d["b3"] else None}
                                 for x in sorted(watch)}}
            per_query[set_name][q["id"]] = entry

    summary = {}
    for set_name, rows in sets.items():
        ids = [q["id"] for q in rows]
        summary[set_name] = {}
        for s in SCOPES:
            out = {"metrics": {}, "warnings": {}, "pairs": {}, "relevant_membership": {}}
            for arm in ARMS:
                pq = [per_query[set_name][i][s][arm] for i in ids]
                out["metrics"][arm] = {mt: round(statistics.fmean(r[mt] for r in pq), 4) for mt in METRICS} | {
                    "hn_all@5_total": sum(r["hn_all@5"] for r in pq),
                    "hn_above_first_relevant_total": sum(r["hn_above_first_relevant"] for r in pq)}
                counts = {}
                for i in ids:
                    for w in per_query[set_name][i][s][arm]["warnings"]:
                        counts.setdefault(w["type"], []).append(f"{i}:{w['doc']}@{w['rank']}")
                out["warnings"][arm] = counts
            for dense in ("bge", "qwen"):
                c = {}
                for i in ids:
                    for x in per_query[set_name][i]["relevant"]:
                        c.setdefault(per_query[set_name][i][s][f"diag_{dense}"]["docs"][x]["membership"], []).append(f"{i}:{x}")
                out["relevant_membership"][dense] = c
            for a, b in PAIRS:
                base = {i: per_query[set_name][i][s][a] for i in ids}
                other = {i: per_query[set_name][i][s][b] for i in ids}
                out["pairs"][f"{a}->{b}"] = {mt: F.paired_compare(base, other, ids, mt) for mt in COMPARED} | {
                    "top5_identical": sum(base[i]["ranking"][:5] == other[i]["ranking"][:5] for i in ids)}
            summary[set_name][s] = out
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "status": "exploratory, post-hoc; development sets only; not an independent validation",
              "code_sha256": code_hashes(), "gate": {"reproduced_e16": True, "compared": 4 * 2 * 43},
              "corpus": {"chunks": len(chunks), "input_fingerprint": fp, "doc_versions_sha256": dv},
              "compat_min_cosine_bge": compat.min_cosine, "gpu": gpu_info(), "stages": stages, "preflight": log,
              "holdout_used": False, "db_writes": False, "re_embedded": False, "acl_verified": False,
              "latency_note": "GPU experiment values; not production response times", "python": platform.python_version(),
              "summary": summary, "per_query": per_query, "total_s": round(time.perf_counter() - t_start, 3)}
    write_json(args.out / "f01-report.json", report)
    print(json.dumps({"gate": report["gate"], "stages": stages,
                      "metrics": {n: {s: summary[n][s]["metrics"] for s in SCOPES} for n in summary}}, ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=ROOT / "storage/rag/exp-f01/config.json")
    r = sub.add_parser("run")
    r.add_argument("--config", type=Path, default=ROOT / "storage/rag/exp-f01/config.json")
    r.add_argument("--sha256", required=True)
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--gold", type=Path, required=True)
    r.add_argument("--cache", required=True)
    r.add_argument("--challenge", type=Path, required=True)
    r.add_argument("--ce5-report", type=Path, required=True)
    r.add_argument("--expc-dir", type=Path, required=True)
    r.add_argument("--out", type=Path, default=ROOT / "storage/rag/exp-f01")
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
