"""E16: five pipelines with the BGE cross-encoder on GPU — Dev30 + approved Challenge v1.0, Scope OFF/ON (development).

  $env:PYTHONPATH='ai;backend'; $env:HF_HUB_OFFLINE='1'
  python -m rag_gold_v2.ce5 freeze --out storage/rag/exp-ce5/config.json
  python -m rag_gold_v2.ce5 run --sha256 <cfg> --env-file <env> --gold <xlsx> --cache <hub> --challenge <csv> \
      --e1-report <e1-report.json> --cerrf-expected <expected.json> --e13-dir <fusion dir> --e14-dir <challenge dir> \
      --expc-dir <exp-c dir> --out storage/rag/exp-ce5

Arms (pre-registered; nothing tuned on these results):
  A  BGE-M3 + RRF k=60 (= E0/B0/C0), no CE.
  B  BGE-M3 + RRF Top10 -> CE-RRF@10 (the validated rag_gold_v2.cerrf setting, unchanged).
  C  BGE-M3 + DBSF (= B3): DBSF ONLY SELECTS the CE input Top10 (and keeps ranks 11+); the final Top10 order is the
     common CE-RRF@10 rule below. This is NOT a direct combination of DBSF scores with CE scores.
  D  Qwen3-Embedding-0.6B fp32 (stored C1 corpus vectors) + RRF Top10 -> CE-RRF@10.
  E  Qwen3-Embedding-0.6B fp32 + DBSF Top10 (selection only, as C) -> CE-RRF@10.
Common CE-RRF@10 rule (B-E): CE input = the arm's base Top10; representative chunk = each document's best-ranked chunk
  in the arm's BM25 / Dense top-50 lists (E0 rule); pair (query, title + "\\n" + chunk text); CE rank by score desc,
  ties by base rank; final key = 1/(60+BM25 doc rank) + 1/(60+arm Dense doc rank) + 1/(60+CE rank), ties (best of
  BM25/Dense/CE rank, base rank) = rag_gold_v2.cerrf.cerrf_order; ranks 11+ keep the base order.
  For B this is exactly the validated CE-RRF@10 (gate).
Pure CE (secondary, no extra inference): the same CE scores re-sort the Top10 by CE rank alone; ranks 11+ = base.
CE: BAAI/bge-reranker-v2-m3 @953dc6f6, CUDA float32, max_length 512, batch 32, default activation, one predict call
  per (question, Scope, arm) Top10 exactly as cerrf.py; warm-up excluded.
GPU: CUDA only (no CPU fallback); BGE-M3 -> Qwen -> CE loaded one at a time and released; preflight before each model
  (AC, free RAM >= 4 GiB, free VRAM); any CUDA/OOM/model error stops the run with a failure file.
Gates (stop before any comparison): A == E13/E14 B0; B Dev30 CE scores == stored E1 (<= 1e-4) and final Top10 ==
  CE-RRF expected.json; C base == E13/E14 B3; D base == exp-c C1 RRF; E: Qwen dense == exp-c C1 dense and the DBSF code
  is the pinned fusion.py (same arm_scores as the C gate) with E13 invariants; Challenge CE determinism re-score.
Timings are GPU experiment values and are NOT production response times (the production API encodes on CPU).
Never: Holdout18, DB writes, re-indexing, corpus re-embedding, parameter changes, production code changes.
"""

import argparse
from datetime import datetime, timezone
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import time

import numpy as np

from rag_gold_v2.__main__ import DEPTH, ROOT, SCOPES, TorchEncoder, gpu_info, query_metrics, sha256_file, write_json
from rag_gold_v2 import cerrf as CR
from rag_gold_v2 import exp_c as XC
from rag_gold_v2 import fusion as F
from rag_gold_v2.challenge_eval import load_challenge

CONFIG_VERSION = "exp-ce5-e16-v1"
ARMS = ("A", "B", "C", "D", "E")
CE_ARMS = ("B", "C", "D", "E")
BASE = {"A": ("bge", "rrf"), "B": ("bge", "rrf"), "C": ("bge", "dbsf"), "D": ("qwen", "rrf"), "E": ("qwen", "dbsf")}
TOP_N, RRF_K = CR.TOP_N, CR.RRF_K
FOCUS = ("G030", "G011", "CH-04", "CH-06", "CH-08", "CH-09")
PAIRS = (("A", "B"), ("B", "C"), ("B", "D"), ("B", "E"), ("D", "E"))
VRAM_NEED_MIB = {"bge": 3000, "qwen": 3500, "ce": 3500}
DETERMINISM_TOL = 1e-6
INPUTS = {"e1_report": CR.E1_REPORT_SHA256,
          "cerrf_expected": "cd61cd5dbc75d29c6c996938d2722fac9a1422c7db8bf69099c65f0cb4bed9fe",
          "e13_report": XC.E13_REPORT_SHA256, "e14_report": XC.E14_REPORT_SHA256,
          "expc_report": "bd5c6d42ae89f5b24fca28254bb07fdbcb7252d547a8791e330f0c590713ebf6",
          "c1_vectors_file": "53ad2c433ce1b0970abd762edb7d2991986e7b0c00d6f86319d92c9b0bfc25a8",
          "challenge_csv": XC.CHALLENGE_SHA256}
CODE_FILES = ("ai/rag_gold_v2/ce5.py", "ai/rag_gold_v2/cerrf.py", "ai/rag_gold_v2/exp_c.py", "ai/rag_gold_v2/fusion.py",
              "ai/rag_gold_v2/challenge_eval.py", "ai/rag_gold_v2/__main__.py")
PINNED_CODE = {"ai/rag_gold_v2/cerrf.py": "fed0448c4101a3024ccb30ceca06be63ae807efed41002ece847759053778af8",
               "ai/rag_gold_v2/fusion.py": "be944f4010c6009f1afbbe27287458da641f6edfb7956f93678e02546bc6f986",
               "ai/rag_gold_v2/exp_c.py": "c7361597a9ba9d2700ca5969a6dd3fbabad1a32b375307178f4efc51861982ff",
               "ai/rag_gold_v2/challenge_eval.py": "d45f53f8db08cd8ff69a7774ca403ccd8566b731d1874f4eb46ab99bacb00535",
               "ai/rag_gold_v2/__main__.py": "b3df582a79013b6a9a60a8fef70c7afe456c48b0caede183731f5172961febbc"}
METRICS = ("hit@5", "recall@5", "mrr@5", "ndcg@5", "recall@10", "mrr@10", "ndcg@10")
COMPARED = ("recall@5", "mrr@5", "ndcg@5", "hn_all@5", "hn_above_first_relevant")


# ---------- pure functions (unit-tested without DB/model/GPU) ----------

def doc_lists(retriever, query, scope, doc_of):
    return {r: F.list_documents(retriever.rank_chunks(query, r, scope, DEPTH), doc_of) for r in F.RETRIEVERS}


def rrf_from_ranks(bm25_rank, dense_rank, k: int = RRF_K) -> float:
    """Same summation order as Retriever._document_rrf (0.0 + bm25 term + dense term)."""
    s = 0.0
    for r in (bm25_rank, dense_rank):
        if r:
            s += 1 / (k + r)
    return s


def cerrf_rows(base: list[str], list_rank: dict) -> list[tuple]:
    """[(doc, rrf(BM25 rank, Dense rank), base rank, bm25 rank, dense rank)] in base order (cerrf.cerrf_order input)."""
    return [(d, rrf_from_ranks(list_rank["bm25"].get(d), list_rank["dense"].get(d)), i + 1,
             list_rank["bm25"].get(d), list_rank["dense"].get(d)) for i, d in enumerate(base)]


def pure_ce_order(base: list[str], ce_rank: dict, top_n: int = TOP_N) -> list[str]:
    return sorted(base[:top_n], key=lambda d: ce_rank[d]) + base[top_n:]


def ce_input_recall(base: list[str], relevant, top_n: int = TOP_N) -> float:
    rel = set(relevant)
    return len(rel & set(base[:top_n])) / len(rel)


def code_hashes() -> dict:
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in CODE_FILES}


def frozen_config() -> dict:
    return {"version": CONFIG_VERSION, "code_sha256": code_hashes(), "pinned_code_sha256": PINNED_CODE,
            "inputs_sha256": INPUTS, "arms": {a: {"dense": BASE[a][0], "candidate_fusion": BASE[a][1],
                                                 "ce": a in CE_ARMS} for a in ARMS},
            "dbsf_role": "selects the CE input Top10 and ranks 11+ only; final Top10 = common CE-RRF@10 rule",
            "ce_rrf_rule": "1/(60+BM25 doc rank) + 1/(60+arm Dense doc rank) + 1/(60+CE rank); cerrf.cerrf_order ties",
            "pure_ce": "secondary; same CE scores, Top10 by CE rank; no extra inference",
            "ce": {"model": CR.RERANKER_ID, "revision": CR.RERANKER_REVISION, "device": "cuda", "dtype": "float32",
                   "max_length": CR.MAX_LENGTH, "batch_size": CR.BATCH_SIZE, "top_n": TOP_N,
                   "pair": "query, title + '\\n' + representative chunk text", "calls": "one per (question, Scope, arm)"},
            "qwen": {"vectors": "stored exp-c C1 fp32 file (no corpus re-embedding)", "query": "CUDA fp32, model-card prompt"},
            "bge": "BGE-M3 fp32 CUDA query encoding, stored DB vectors", "rrf_k": RRF_K, "depth": DEPTH,
            "fusion_weight_dense": F.WEIGHT_DENSE, "scopes": list(SCOPES),
            "sets": "Dev30 + Challenge v1.0 (development only; not an independent holdout)",
            "gpu_policy": {"cuda_only": True, "cpu_fallback": False, "sequential_loading": True,
                           "min_free_ram_gib": XC.MIN_FREE_RAM_GIB, "vram_need_mib": VRAM_NEED_MIB},
            "gates": ["A == E13/E14 B0", "B: Dev30 CE == E1 (<=1e-4) and Top10 == cerrf expected",
                      "C base == E13/E14 B3", "D base == exp-c C1 hybrid_doc", "E: Qwen dense == exp-c C1 dense; pinned DBSF",
                      f"Challenge CE determinism (<= {DETERMINISM_TOL})"],
            "pairs": [list(p) for p in PAIRS], "focus": list(FOCUS),
            "latency": "raw GPU experiment values; not production response times; no thresholds",
            "not_used": ["Holdout18", "parameter tuning", "DB writes", "corpus re-embedding", "production changes"],
            "acl": "not verified (offline_no_acl)"}


# ---------- runtime ----------

class Stop(SystemExit):
    pass


def preflight(stage: str, log: list) -> None:
    import torch
    if not torch.cuda.is_available():
        raise Stop("STOP: CUDA not available (no CPU fallback)")
    p = F.power_status()
    rec = {"stage": stage, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ac_online": p["ac_online"],
           "battery_percent": p["battery_percent"], "free_ram_gib": XC.free_ram_gib(), "free_vram_mib": XC.free_vram_mib(),
           "need_vram_mib": VRAM_NEED_MIB[stage]}
    rec["stop_reasons"] = XC.preflight_decision(rec["ac_online"], rec["free_ram_gib"], rec["free_vram_mib"],
                                                rec["need_vram_mib"])
    log.append(rec)
    if rec["stop_reasons"]:
        raise Stop(f"STOP before {stage}: {rec['stop_reasons']}")


def release():
    import torch
    gc.collect()
    torch.cuda.empty_cache()


def encode_all(name, encode, texts):
    import torch
    torch.cuda.reset_peak_memory_stats()
    out, ms = {}, []
    for t in texts:
        torch.cuda.synchronize(); s0 = time.perf_counter()
        out[t] = encode(t)
        torch.cuda.synchronize(); ms.append((time.perf_counter() - s0) * 1000)
    return out, {"stage": name, "per_query_ms": F.latency_stats(ms), "peak_allocated_mib": int(torch.cuda.max_memory_allocated() // 2**20)}


def cmd_freeze(args):
    if args.out.exists():
        raise FileExistsError(f"{args.out} exists; a frozen config is never rewritten")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(frozen_config(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    print(digest)


def fail(args, kind, detail, log):
    write_json(args.out / "ce5-gate-failed.json", {"kind": kind, "detail": detail, "preflight": log})
    raise Stop(f"STOP: {kind} ({len(detail) if isinstance(detail, list) else detail})")


def cmd_run(args):
    t_start = time.perf_counter()
    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    if json.loads(args.config.read_text(encoding="utf-8")) != json.loads(json.dumps(frozen_config(), sort_keys=True)):
        raise ValueError("code differs from the frozen config")
    if any(code_hashes()[f] != h for f, h in PINNED_CODE.items()):
        raise ValueError("a pinned experiment file differs")
    paths = {"e1_report": args.e1_report, "cerrf_expected": args.cerrf_expected,
             "e13_report": args.e13_dir / "fusion-report.json", "e14_report": args.e14_dir / "challenge-report.json",
             "expc_report": args.expc_dir / "exp-c-report.json", "c1_vectors_file": args.expc_dir / "C1-vectors.npy",
             "challenge_csv": args.challenge}
    bad_inputs = [k for k, p in paths.items() if sha256_file(p) != INPUTS[k]]
    if bad_inputs:
        raise ValueError(f"input files differ from recorded hashes: {bad_inputs}")
    for name in ("ce5-report.json", "ce5-gate-failed.json"):
        if (args.out / name).exists():
            raise FileExistsError(f"{args.out / name} exists; refusing to overwrite")
    XC.verify_model_files(args.cache)
    log = []
    import torch
    if not torch.cuda.is_available():
        raise Stop("STOP: CUDA not available (no CPU fallback)")

    from rag_step1.embedding import PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_service.compat import CorpusConfig, check_compatibility
    from rag_step2.retriever import Retriever
    from rag_step2.scope import UNRESTRICTED, scope_from_gold
    from rag_gold_v2.__main__ import dev_hard_negatives
    from rag_gold_v2.challenge_eval import rank_b0_b3
    from rag_step2.tokenizer import tokenize

    corpus, docs, fp, dv, reference = XC.load_read_only_corpus(args.env_file)
    if sha256_file(args.gold) != reference["gold_sha256"]:
        raise ValueError("Gold xlsx differs from the E0 reference")
    hard = dev_hard_negatives(args.gold)
    dev = [{"id": q.query_id, "query": q.query, "relevant": sorted(q.relevant_documents),
            "hard_negatives": hard[q.query_id], "filters": q.metadata_filters} for q in load_dev_gold(args.gold).queries]
    sets = {"dev30": dev, "challenge": load_challenge(args.challenge)}
    chunks = corpus.chunks
    doc_of = lambda p: chunks[p].document.doc_key  # noqa: E731
    doc_positions = {}
    for p, ch in enumerate(chunks):
        doc_positions.setdefault(ch.document.doc_key, []).append(p)
    doc_positions = {d: np.array(v) for d, v in doc_positions.items()}
    texts = [q["query"] for rows in sets.values() for q in rows]
    qvec_c1 = np.load(paths["c1_vectors_file"])
    meta = json.loads((args.expc_dir / "C1-vectors.meta.json").read_text(encoding="utf-8"))
    vbad = XC.meta_problems(meta, "C1", qvec_c1, fp, dv) + XC.vector_problems(qvec_c1, len(chunks))
    if vbad:
        fail(args, "C1 vector file check", vbad, log)
    e13 = json.loads(paths["e13_report"].read_text(encoding="utf-8"))
    e14 = json.loads(paths["e14_report"].read_text(encoding="utf-8"))
    expc = json.loads(paths["expc_report"].read_text(encoding="utf-8"))
    e1 = json.loads(paths["e1_report"].read_text(encoding="utf-8"))
    expected = json.loads(paths["cerrf_expected"].read_text(encoding="utf-8"))
    stages = []

    # ---- 1. BGE-M3 query vectors (CUDA fp32), released afterwards
    try:
        preflight("bge", log)
        bge = TorchEncoder(PINNED_REVISION, "cuda", args.cache)
        compat = check_compatibility(CorpusConfig(reference["corpus"]["model_tag"], "structure-v1-800"), bge, corpus)
        qv_bge, st = encode_all("bge-m3 query (cuda fp32)", bge.encode_query, texts)
        stages.append(st)
        del bge
        release()
        # ---- 2. Qwen query vectors (CUDA fp32), corpus vectors from the stored C1 file
        preflight("qwen", log)
        qwen = XC.QwenEncoder("C1", args.cache)
        qv_qwen, st = encode_all("qwen3-embedding query (cuda fp32)", qwen.encode_query, texts)
        stages.append(st)
        del qwen
        release()
    except torch.cuda.OutOfMemoryError as exc:
        fail(args, "CUDA out of memory during query encoding", str(exc), log)

    retr = {"bge": Retriever(corpus, lambda s: qv_bge[s]),
            "qwen": Retriever(corpus, lambda s: qv_qwen[s], vectors=qvec_c1)}
    qvecs = {"bge": qv_bge, "qwen": qv_qwen}

    # ---- 3. base rankings for every arm (numpy only) + base gates
    base, info, gate = {}, {}, []
    for set_name, rows in sets.items():
        for q in rows:
            gscope = scope_from_gold(q["filters"])[0]
            for s in SCOPES:
                scope = UNRESTRICTED if s == "off" else gscope
                for dense in ("bge", "qwen"):
                    rk, diag, bad = rank_b0_b3(retr[dense], q["query"], qvecs[dense][q["query"]], scope, doc_of,
                                               doc_positions, tokenize)
                    gate += [f"{set_name} {q['id']}/{s}/{dense}: {b}" for b in bad]
                    lists = doc_lists(retr[dense], q["query"], scope, doc_of)
                    best = F.best_rank_position(lists)
                    list_rank = {r: {d: i + 1 for i, (d, _, _) in enumerate(lists[r])} for r in F.RETRIEVERS}
                    info[(set_name, q["id"], s, dense)] = {"best": best, "list_rank": list_rank,
                                                           "bm_docs": diag["bm_docs"], "de_docs": diag["de_docs"]}
                    for arm in ARMS:
                        if BASE[arm][0] == dense:
                            base[(set_name, q["id"], s, arm)] = rk["B0" if BASE[arm][1] == "rrf" else "B3"]
                    if dense == "bge":
                        hyb = retr["bge"].rank_chunks(q["query"], "hybrid_doc", scope, DEPTH)
                        if [doc_of(p) for p, _ in hyb[:TOP_N]] != rk["B0"][:TOP_N] or any(
                                best[doc_of(p)][1] != p for p, _ in hyb[:TOP_N]):
                            gate.append(f"{set_name} {q['id']}/{s}: representative chunk differs from hybrid_doc")
    for set_name, ref in (("dev30", e13), ("challenge", e14)):
        for qid in ref["per_query"]:
            for s in SCOPES:
                for arm, key in (("A", "B0"), ("C", "B3")):
                    if base[(set_name, qid, s, arm)] != ref["per_query"][qid][s][key]["ranking"]:
                        gate.append(f"{set_name} {qid}/{s}: {arm} base != stored {key}")
    for set_name in ("dev30", "challenge"):
        for qid, by_scope in expc["per_query"]["C1"][set_name].items():
            for s in SCOPES:
                if base[(set_name, qid, s, "D")] != by_scope[s]["hybrid_doc"]["ranking"]:
                    gate.append(f"{set_name} {qid}/{s}: D base != exp-c C1 RRF")
                if info[(set_name, qid, s, "qwen")]["de_docs"] != by_scope[s]["dense"]["ranking"]:
                    gate.append(f"{set_name} {qid}/{s}: Qwen dense != exp-c C1 dense")
    if gate:
        fail(args, "base reproduction gate", gate, log)

    # ---- 4. CE (CUDA fp32), one predict call per (question, Scope, arm) Top10, as cerrf.py
    try:
        preflight("ce", log)
        from sentence_transformers import CrossEncoder
        torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        ce = CrossEncoder(CR.RERANKER_ID, revision=CR.RERANKER_REVISION, device="cuda", max_length=CR.MAX_LENGTH,
                          cache_folder=args.cache, local_files_only=True)
        ce.model.float()
        ce.model.eval()
        ce_load_s = time.perf_counter() - t0
        if next(ce.model.parameters()).device.type != "cuda" or next(ce.model.parameters()).dtype != torch.float32:
            fail(args, "CE not on CUDA float32", str(next(ce.model.parameters()).device), log)

        def predict(pairs):
            torch.cuda.synchronize(); s0 = time.perf_counter()
            sc = ce.predict(pairs, batch_size=CR.BATCH_SIZE, show_progress_bar=False, convert_to_numpy=True)
            torch.cuda.synchronize()
            return [float(x) for x in sc], (time.perf_counter() - s0) * 1000

        predict([("워밍업", "워밍업 문장")])
        ce_scores, ce_ms, pairs_of = {}, [], {}
        for key, ranking in base.items():
            set_name, qid, s, arm = key
            if arm not in CE_ARMS:
                continue
            top = ranking[:TOP_N]
            best = info[(set_name, qid, s, BASE[arm][0])]["best"]
            q = next(x for x in sets[set_name] if x["id"] == qid)
            pairs = [(q["query"], f"{docs[d].title}\n{chunks[best[d][1]].text}") for d in top]
            sc, ms = predict(pairs)
            ce_scores[key], pairs_of[key] = dict(zip(top, sc)), pairs
            ce_ms.append(ms)
        det = []
        for key in [k for k in ce_scores if k[0] == "challenge" and k[3] == "B"][:6]:
            again, _ = predict(pairs_of[key])
            det.append(max(abs(a - b) for a, b in zip(again, [ce_scores[key][d] for d in base[key][:TOP_N]])))
        ce_peak = int(torch.cuda.max_memory_allocated() // 2**20)
        del ce
        release()
    except torch.cuda.OutOfMemoryError as exc:
        fail(args, "CUDA out of memory during CE", str(exc), log)
    stages.append({"stage": "bge-reranker-v2-m3 CE (cuda fp32)", "load_s": round(ce_load_s, 3),
                   "per_call_ms": F.latency_stats(ce_ms), "calls": len(ce_ms), "peak_allocated_mib": ce_peak})

    # ---- 5. final orders + CE gates
    final, cegate = {}, []
    for key, ranking in base.items():
        set_name, qid, s, arm = key
        if arm == "A":
            final[(key, "base")] = ranking
            continue
        top = ranking[:TOP_N]
        cr = CR.ce_ranks(top, ce_scores[key])
        rows = cerrf_rows(ranking, info[(set_name, qid, s, BASE[arm][0])]["list_rank"])
        final[(key, "cerrf")] = CR.cerrf_order(rows, cr)
        final[(key, "pure")] = pure_ce_order(ranking, cr)
        final[(key, "base")] = ranking
        if set_name == "dev30" and arm == "B":
            stored = {x["doc"]: x["rerank_score"] for x in e1["per_query"][qid][s]["e0"]["top10"]}
            if list(stored) != top:
                cegate.append(f"{qid}/{s}: stored E1 Top10 differs")
            elif max(abs(ce_scores[key][d] - stored[d]) for d in top) > CR.CE_TOLERANCE:
                cegate.append(f"{qid}/{s}: CE score differs from E1 > {CR.CE_TOLERANCE}")
            if final[(key, "cerrf")][:TOP_N] != expected["per_query"][qid][s]["top10"]:
                cegate.append(f"{qid}/{s}: B Top10 != CE-RRF expected")
    if max(det) > DETERMINISM_TOL:
        cegate.append(f"CE re-score difference {max(det)} > {DETERMINISM_TOL}")
    if cegate:
        fail(args, "CE reproduction gate", cegate, log)

    # ---- 6. metrics
    per_query = {}
    for set_name, rows in sets.items():
        per_query[set_name] = {}
        for q in rows:
            gscope = scope_from_gold(q["filters"])[0]
            rel, hn = q["relevant"], q["hard_negatives"]
            hn_scope = sorted(h for h in hn if gscope.allows(docs[h]))
            tags = {**{d: "HN" for d in hn}, **{d: "RELEVANT" for d in rel}}
            entry = {"query": q["query"], "relevant": rel, "hard_negatives": hn}
            for s in SCOPES:
                entry[s] = {}
                for arm in ARMS:
                    key = (set_name, q["id"], s, arm)
                    inf = info[(set_name, q["id"], s, BASE[arm][0])]
                    cell = {"ce_input_recall@10": ce_input_recall(base[key], rel), "top10_set": sorted(base[key][:TOP_N])}
                    for variant in (("base",) if arm == "A" else ("base", "cerrf", "pure")):
                        ranking = final[(key, variant)]
                        m = query_metrics(ranking, rel, hn, hn_scope, inf["bm_docs"], inf["de_docs"])
                        m.pop("failures", None)
                        m["hn_above_first_relevant"] = F.hn_above_first_relevant(ranking, rel, hn)
                        m["top5"] = [f"{d}{'*' if tags.get(d) == 'RELEVANT' else ('!' if tags.get(d) == 'HN' else '')}"
                                     for d in ranking[:5]]
                        m["ranking"] = ranking
                        cell[variant] = m
                    if arm in CE_ARMS:
                        top = base[key][:TOP_N]
                        cr = CR.ce_ranks(top, ce_scores[key])
                        cell["ce"] = [{"doc": d, "tag": tags.get(d, ""), "base_rank": i + 1,
                                       "bm25_rank": inf["list_rank"]["bm25"].get(d), "dense_rank": inf["list_rank"]["dense"].get(d),
                                       "ce_score": round(ce_scores[key][d], 6), "ce_rank": cr[d],
                                       "cerrf_rank": final[(key, "cerrf")].index(d) + 1} for i, d in enumerate(top)]
                    entry[s][arm] = cell
            per_query[set_name][q["id"]] = entry

    def cell(set_name, qid, s, arm, variant):
        c = per_query[set_name][qid][s][arm]
        return c["base" if arm == "A" else variant]

    summary = {}
    for set_name, rows in sets.items():
        ids = [q["id"] for q in rows]
        summary[set_name] = {}
        for s in SCOPES:
            out = {"metrics": {}, "ce_input_recall@10": {}, "top10_set_identical_vs_B": {}, "pairs": {}}
            for arm in ARMS:
                for variant in (("base",) if arm == "A" else ("base", "cerrf", "pure")):
                    pq = [cell(set_name, i, s, arm, variant) for i in ids]
                    out["metrics"][f"{arm}.{variant}"] = {m: round(statistics.fmean(r[m] for r in pq), 4) for m in METRICS} | {
                        "hn_all@5_total": sum(r["hn_all@5"] for r in pq),
                        "hn_above_first_relevant_total": sum(r["hn_above_first_relevant"] for r in pq)}
                out["ce_input_recall@10"][arm] = round(statistics.fmean(per_query[set_name][i][s][arm]["ce_input_recall@10"]
                                                                        for i in ids), 4)
                out["top10_set_identical_vs_B"][arm] = sum(per_query[set_name][i][s][arm]["top10_set"] ==
                                                           per_query[set_name][i][s]["B"]["top10_set"] for i in ids)
            for a, b in PAIRS:
                for variant in ("cerrf", "pure"):
                    va = "base" if a == "A" else variant
                    bs = {i: cell(set_name, i, s, a, va) for i in ids}
                    ot = {i: cell(set_name, i, s, b, variant) for i in ids}
                    out["pairs"][f"{a}->{b}.{variant}"] = {m: F.paired_compare(bs, ot, ids, m) for m in COMPARED}
            summary[set_name][s] = out
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "code_sha256": code_hashes(), "inputs_sha256": INPUTS,
              "corpus": {"chunks": len(chunks), "documents": len(docs), "input_fingerprint": fp, "doc_versions_sha256": dv},
              "sets": "Dev30 + Challenge v1.0 (development only; not an independent holdout)", "holdout_used": False,
              "db_writes": False, "re_embedded": False, "acl_verified": False,
              "gates": {"base": "passed", "ce_dev30_vs_e1_and_expected": "passed",
                        "challenge_ce_determinism_max_abs": max(det)},
              "compat_min_cosine_bge": compat.min_cosine, "gpu": gpu_info(), "stages": stages, "preflight": log,
              "latency_note": "GPU experiment values; not production response times (production encodes on CPU)",
              "python": platform.python_version(), "summary": summary, "per_query": per_query,
              "total_s": round(time.perf_counter() - t_start, 3)}
    write_json(args.out / "ce5-report.json", report)
    print(json.dumps({"gates": report["gates"], "stages": stages,
                      "summary": {n: {s: summary[n][s]["metrics"] for s in SCOPES} for n in summary}},
                     ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=ROOT / "storage/rag/exp-ce5/config.json")
    r = sub.add_parser("run")
    r.add_argument("--config", type=Path, default=ROOT / "storage/rag/exp-ce5/config.json")
    r.add_argument("--sha256", required=True)
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--gold", type=Path, required=True)
    r.add_argument("--cache", required=True)
    r.add_argument("--challenge", type=Path, required=True)
    r.add_argument("--e1-report", type=Path, required=True)
    r.add_argument("--cerrf-expected", type=Path, required=True)
    r.add_argument("--e13-dir", type=Path, required=True)
    r.add_argument("--e14-dir", type=Path, required=True)
    r.add_argument("--expc-dir", type=Path, required=True)
    r.add_argument("--out", type=Path, default=ROOT / "storage/rag/exp-ce5")
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
