"""E18: final RE-VALIDATION on Gold v2 Holdout18 of five frozen pipelines (GPU). NOT a blind / independent evaluation:
Holdout18 was already evaluated once (E5 holdout_final, 2026-11-09, E0 vs CE-RRF@10, verdict FAIL).

  $env:PYTHONPATH='ai;backend'; $env:HF_HUB_OFFLINE='1'
  python -m rag_gold_v2.final_holdout freeze --out storage/rag/final-holdout/config.json
  python -m rag_gold_v2.final_holdout run --sha256 <cfg> --env-file <env> --gold <xlsx> --cache <hub> --challenge <csv> \
      --e1-report <e1> --cerrf-expected <expected.json> --ce5-report <ce5-report.json> --past-holdout <holdout-final-report.json> \
      --expc-dir <exp-c dir> --out storage/rag/final-holdout

Arms (all frozen implementations; no parameter is chosen here):
  B0 BGE-M3 + RRF k=60, no CE                          (= E16 A.base)
  B1 BGE-M3 + DBSF (E13 B3), no CE                      (= E16 C.base)
  B2 BGE-M3 + RRF Top10 -> CE-RRF@10                    (= E16 B.cerrf = E5 CE-RRF@10)
  B3 BGE-M3 + DBSF Top10 (selection only) -> CE-RRF@10  (= E16 C.cerrf)
  B4 Qwen3-Embedding-0.6B fp32 (stored C1 vectors) + DBSF, no CE (= E16 E.base = E17 F1)
Order enforced in code: (1) hashes; (2) Dev30 + Challenge run with every gate (E16 rankings for all arms, B2 CE scores vs
E1 <= 1e-4 and Top10 == CE-RRF expected, Qwen file fingerprint) -> on failure stop WITHOUT reading holdout rows;
(3) holdout rows read once (18 expected) with labels as written; (4) consistency: B0 / B2 Holdout Top10 == the E5
holdout_final E0 / CE-RRF Top10 (both Scopes); on mismatch the run stops and no holdout metric is written.
CUDA fp32 only (no CPU fallback); BGE-M3 -> Qwen -> CE loaded one at a time and released; preflight before each model.
Timings are GPU experiment values, not production response times. Dev30, Challenge13 and Holdout18 are reported
separately and never pooled. No tuning or arm change after reading holdout results.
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
from rag_gold_v2 import cerrf as CR
from rag_gold_v2 import exp_c as XC
from rag_gold_v2 import fusion as F
from rag_gold_v2.challenge_eval import doc_master, load_challenge
from rag_gold_v2.f01 import warnings_for

CONFIG_VERSION = "final-holdout-e18-revalidation-v1"
ARMS = {"B0": ("bge", "B0", False), "B1": ("bge", "B3", False), "B2": ("bge", "B0", True),
        "B3": ("bge", "B3", True), "B4": ("qwen", "B3", False)}
E16_KEY = {"B0": ("A", "base"), "B1": ("C", "base"), "B2": ("B", "cerrf"), "B3": ("C", "cerrf"), "B4": ("E", "base")}
INPUTS = dict(C5.INPUTS, ce5_report="5aab5163ec808f5ac98512195353ebe5e5d19e5ac62aa861bb8d3c60c493a449",
              f01_report="e9e9886293d812e0b2795009f12137c845f6d5b498b615b43a07b288315c5c6b",
              past_holdout_report="e5783f8e52834884b12a05591b8c6210e4e9a5bbb200b9b0bfdfdec6f0ee2fe6",
              gold_xlsx="4e42ec53aebf060dcc949eac01e9fb1e622c51c74ba9abfb6d416cb68785d9e1")
PINNED = dict(C5.PINNED_CODE, **{"ai/rag_gold_v2/ce5.py": "7539101f6d75a1242e2f17e5669a0b6380cce06b19931f1840b7f558298bbb40",
                                 "ai/rag_gold_v2/f01.py": "d91a13f4e7426af65efed49bbf673b83a93c7210566723385a0a49fbdfaf5ca5"})
CODE_FILES = ("ai/rag_gold_v2/final_holdout.py",) + tuple(PINNED)
METRICS = ("hit@5", "recall@5", "mrr@5", "ndcg@5", "recall@10", "mrr@10", "ndcg@10")
COMPARED = ("recall@5", "mrr@5", "ndcg@5", "recall@10", "hn_all@5", "hn_above_first_relevant")
HOLDOUT_N = 18
TOP_N = CR.TOP_N


# ---------- pure functions ----------

def split_ids(raw) -> list[str]:
    return sorted(p.strip() for p in str(raw or "").split("|") if p.strip())


def parse_holdout(rows: list[dict]) -> list[dict]:
    """split=holdout rows as written; any malformed label stops the run (labels are never edited)."""
    out = []
    for r in rows:
        rel, hn = split_ids(r["relevant_doc_ids"]), split_ids(r["hard_negative_doc_ids"])
        if not str(r["query"] or "").strip() or set(rel) & set(hn):
            raise ValueError(f"{r['query_id']}: empty query or relevant/HN overlap")
        filters = tuple(sorted(json.loads(r["metadata_filters"] or "{}").items()))
        out.append({"id": r["query_id"], "query": r["query"], "query_type": r["query_type"], "relevant": rel,
                    "hard_negatives": hn, "filters": filters, "eval_status": r.get("eval_status")})
    if len(out) != HOLDOUT_N or len({q["id"] for q in out}) != HOLDOUT_N:
        raise ValueError(f"expected {HOLDOUT_N} holdout rows")
    return out


def label_fingerprint(rows: list[dict]) -> str:
    canon = [[q["id"], q["query"], q["relevant"], q["hard_negatives"], list(map(list, q["filters"]))] for q in rows]
    return hashlib.sha256(json.dumps(sorted(canon), ensure_ascii=False).encode("utf-8")).hexdigest()


def code_hashes() -> dict:
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in CODE_FILES}


def frozen_config() -> dict:
    return {"version": CONFIG_VERSION, "status": "re-validation on an already-used Holdout18; not blind, not independent",
            "code_sha256": code_hashes(), "pinned_code_sha256": PINNED, "inputs_sha256": INPUTS,
            "arms": {a: {"dense": d, "candidate_fusion": "RRF k=60" if f == "B0" else "DBSF (E13 B3)", "ce_rrf@10": ce}
                     for a, (d, f, ce) in ARMS.items()},
            "e16_equivalent": {a: ".".join(v) for a, v in E16_KEY.items()},
            "fixed": {"bm25": "k1=1.2 b=0.75 (rag_step2.ranking)", "depth": DEPTH, "rrf_k": 60, "scope": "mask first",
                      "grouping": "document by first appearance", "ce": {"model": CR.RERANKER_ID, "revision": CR.RERANKER_REVISION,
                      "device": "cuda", "dtype": "float32", "max_length": CR.MAX_LENGTH, "batch_size": CR.BATCH_SIZE, "top_n": TOP_N},
                      "dbsf_role_with_ce": "selects the CE input Top10 only; final Top10 = common CE-RRF@10 rule",
                      "qwen": "stored C1 fp32 vectors; CUDA fp32 query with the model-card default prompt"},
            "order": ["hashes", "Dev30+Challenge gates", "read Holdout18 once", "Holdout18 evaluation",
                      "consistency with E5 holdout_final Top10 (B0, B2)"],
            "gpu_policy": {"cuda_only": True, "cpu_fallback": False, "sequential_loading": True},
            "reporting": "Dev30, Challenge13, Holdout18 separately; never pooled; paired stats B0 -> each arm",
            "not_used": ["parameter changes", "arm changes after results", "DB writes", "re-embedding", "production changes"],
            "acl": "not verified (offline_no_acl)"}


# ---------- runtime ----------

def read_holdout_rows(xlsx: Path) -> list[dict]:
    from openpyxl import load_workbook
    book = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        rows = iter(book["Gold Set"].values)
        header = next(rows)
        return [dict(zip(header, r)) for r in rows if r and any(r) and dict(zip(header, r)).get("split") == "holdout"]
    finally:
        book.close()


class Pipeline:
    def __init__(self, corpus, docs, qvec_c1, args, log, stages):
        from rag_step2.retriever import Retriever
        self.Retriever = Retriever
        self.corpus, self.docs, self.qvec_c1, self.args, self.log, self.stages = corpus, docs, qvec_c1, args, log, stages
        chunks = corpus.chunks
        self.doc_of = lambda p: chunks[p].document.doc_key  # noqa: E731
        pos = {}
        for p, ch in enumerate(chunks):
            pos.setdefault(ch.document.doc_key, []).append(p)
        self.doc_positions = {d: np.array(v) for d, v in pos.items()}

    def encode(self, texts, label):
        import torch
        from rag_step1.embedding import PINNED_REVISION
        try:
            C5.preflight("bge", self.log)
            bge = TorchEncoder(PINNED_REVISION, "cuda", self.args.cache)
            qv_bge, st = C5.encode_all(f"{label}: bge-m3 query (cuda fp32)", bge.encode_query, texts)
            self.stages.append(st)
            del bge
            C5.release()
            C5.preflight("qwen", self.log)
            qwen = XC.QwenEncoder("C1", self.args.cache)
            qv_qwen, st = C5.encode_all(f"{label}: qwen3-embedding query (cuda fp32)", qwen.encode_query, texts)
            self.stages.append(st)
            del qwen
            C5.release()
        except torch.cuda.OutOfMemoryError as exc:
            raise C5.Stop(f"STOP: CUDA out of memory during encoding: {exc}")
        self.retr = {"bge": self.Retriever(self.corpus, lambda s: qv_bge[s]),
                     "qwen": self.Retriever(self.corpus, lambda s: qv_qwen[s], vectors=self.qvec_c1)}
        self.qv = {"bge": qv_bge, "qwen": qv_qwen}

    def bases(self, sets):
        from rag_step2.scope import UNRESTRICTED, scope_from_gold
        from rag_step2.tokenizer import tokenize
        from rag_gold_v2.challenge_eval import rank_b0_b3
        base, info, bad = {}, {}, []
        for set_name, rows in sets.items():
            for q in rows:
                gscope = scope_from_gold(q["filters"])[0]
                for s in SCOPES:
                    scope = UNRESTRICTED if s == "off" else gscope
                    for dense in ("bge", "qwen"):
                        rk, diag, b = rank_b0_b3(self.retr[dense], q["query"], self.qv[dense][q["query"]], scope,
                                                 self.doc_of, self.doc_positions, tokenize)
                        bad += [f"{set_name} {q['id']}/{s}/{dense}: {x}" for x in b]
                        lists = C5.doc_lists(self.retr[dense], q["query"], scope, self.doc_of)
                        info[(set_name, q["id"], s, dense)] = {
                            "best": F.best_rank_position(lists), "bm_docs": diag["bm_docs"], "de_docs": diag["de_docs"],
                            "list_rank": {r: {d: i + 1 for i, (d, _, _) in enumerate(lists[r])} for r in F.RETRIEVERS}}
                        base[(set_name, q["id"], s, dense, "B0")] = rk["B0"]
                        base[(set_name, q["id"], s, dense, "B3")] = rk["B3"]
        return base, info, bad

    def ce(self, sets, base, info, label):
        import torch
        from sentence_transformers import CrossEncoder
        queries = {(n, q["id"]): q["query"] for n, rows in sets.items() for q in rows}
        try:
            C5.preflight("ce", self.log)
            torch.cuda.reset_peak_memory_stats()
            t0 = time.perf_counter()
            ce = CrossEncoder(CR.RERANKER_ID, revision=CR.RERANKER_REVISION, device="cuda", max_length=CR.MAX_LENGTH,
                              cache_folder=self.args.cache, local_files_only=True)
            ce.model.float()
            ce.model.eval()
            load_s = time.perf_counter() - t0
            p0 = next(ce.model.parameters())
            if p0.device.type != "cuda" or p0.dtype != torch.float32:
                raise C5.Stop("STOP: CE not on CUDA float32")

            def predict(pairs):
                torch.cuda.synchronize(); s0 = time.perf_counter()
                sc = ce.predict(pairs, batch_size=CR.BATCH_SIZE, show_progress_bar=False, convert_to_numpy=True)
                torch.cuda.synchronize()
                return [float(x) for x in sc], (time.perf_counter() - s0) * 1000

            predict([("워밍업", "워밍업 문장")])
            scores, ms = {}, {"B2": [], "B3": []}
            for (set_name, qid, s, dense, fus), ranking in base.items():
                arm = {("bge", "B0"): "B2", ("bge", "B3"): "B3"}.get((dense, fus))
                if arm is None:
                    continue
                top = ranking[:TOP_N]
                best = info[(set_name, qid, s, dense)]["best"]
                pairs = [(queries[(set_name, qid)], f"{self.docs[d].title}\n{self.corpus.chunks[best[d][1]].text}") for d in top]
                sc, t = predict(pairs)
                scores[(set_name, qid, s, arm)] = dict(zip(top, sc))
                ms[arm].append(t)
            peak = int(torch.cuda.max_memory_allocated() // 2**20)
            del ce
            C5.release()
        except torch.cuda.OutOfMemoryError as exc:
            raise C5.Stop(f"STOP: CUDA out of memory during CE: {exc}")
        self.stages.append({"stage": f"{label}: bge-reranker-v2-m3 CE (cuda fp32)", "load_s": round(load_s, 3),
                            "per_call_ms": {a: F.latency_stats(v) for a, v in ms.items() if v}, "peak_allocated_mib": peak})
        return scores

    @staticmethod
    def finals(sets, base, info, scores):
        out = {}
        for set_name, rows in sets.items():
            for q in rows:
                for s in SCOPES:
                    for arm, (dense, fus, ce) in ARMS.items():
                        ranking = base[(set_name, q["id"], s, dense, fus)]
                        if ce:
                            top = ranking[:TOP_N]
                            cr = CR.ce_ranks(top, scores[(set_name, q["id"], s, arm)])
                            ranking = CR.cerrf_order(C5.cerrf_rows(ranking, info[(set_name, q["id"], s, dense)]["list_rank"]), cr)
                        out[(set_name, q["id"], s, arm)] = ranking
        return out


def metrics_for(sets, finals, base, info, scores, docs, meta):
    from rag_step2.scope import scope_from_gold
    per_query, summary = {}, {}
    for set_name, rows in sets.items():
        per_query[set_name] = {}
        for q in rows:
            gscope = scope_from_gold(q["filters"])[0]
            rel, hn = q["relevant"], q["hard_negatives"]
            hn_scope = sorted(h for h in hn if gscope.allows(docs[h]))
            tags = {**{d: "HN" for d in hn}, **{d: "RELEVANT" for d in rel}}
            entry = {"query": q["query"], "query_type": q.get("query_type"), "relevant": rel, "hard_negatives": hn}
            for s in SCOPES:
                entry[s] = {}
                for arm, (dense, fus, ce) in ARMS.items():
                    inf = info[(set_name, q["id"], s, dense)]
                    ranking = finals[(set_name, q["id"], s, arm)]
                    m = query_metrics(ranking, rel, hn, hn_scope, inf["bm_docs"], inf["de_docs"])
                    m.pop("failures", None)
                    cand = base[(set_name, q["id"], s, dense, fus)]
                    m["ce_input_recall@10"] = C5.ce_input_recall(cand, rel)
                    m["hn_above_first_relevant"] = F.hn_above_first_relevant(ranking, rel, hn)
                    m["warnings"] = warnings_for(ranking, rel, meta)
                    m["top5"] = [f"{d}{'*' if tags.get(d) == 'RELEVANT' else ('!' if tags.get(d) == 'HN' else '')}" for d in ranking[:5]]
                    m["ranking"] = ranking
                    if ce:
                        sc = scores[(set_name, q["id"], s, arm)]
                        m["ce_scores_top10"] = {d: round(v, 6) for d, v in sc.items()}
                    entry[s][arm] = m
            per_query[set_name][q["id"]] = entry
        ids = [q["id"] for q in rows]
        summary[set_name] = {}
        for s in SCOPES:
            out = {"metrics": {}, "warnings": {}, "pairs": {}}
            for arm in ARMS:
                pq = [per_query[set_name][i][s][arm] for i in ids]
                out["metrics"][arm] = {mt: round(statistics.fmean(r[mt] for r in pq), 4) for mt in METRICS} | {
                    "ce_input_recall@10": round(statistics.fmean(r["ce_input_recall@10"] for r in pq), 4),
                    "hn_all@5_total": sum(r["hn_all@5"] for r in pq),
                    "hn_above_first_relevant_total": sum(r["hn_above_first_relevant"] for r in pq)}
                w = {}
                for i in ids:
                    for x in per_query[set_name][i][s][arm]["warnings"]:
                        w.setdefault(x["type"], []).append(f"{i}:{x['doc']}@{x['rank']}")
                out["warnings"][arm] = w
            for arm in list(ARMS)[1:]:
                b = {i: per_query[set_name][i][s]["B0"] for i in ids}
                o = {i: per_query[set_name][i][s][arm] for i in ids}
                out["pairs"][f"B0->{arm}"] = {mt: F.paired_compare(b, o, ids, mt) for mt in COMPARED} | {
                    "top5_identical": sum(b[i]["ranking"][:5] == o[i]["ranking"][:5] for i in ids)}
            summary[set_name][s] = out
    return per_query, summary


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
    paths = {"e1_report": args.e1_report, "cerrf_expected": args.cerrf_expected, "ce5_report": args.ce5_report,
             "past_holdout_report": args.past_holdout, "c1_vectors_file": args.expc_dir / "C1-vectors.npy",
             "challenge_csv": args.challenge, "gold_xlsx": args.gold}
    bad = [k for k, p in paths.items() if sha256_file(p) != INPUTS[k]]
    if bad:
        raise ValueError(f"input files differ from recorded hashes: {bad}")
    for name in ("final-report.json", "final-gate-failed.json"):
        if (args.out / name).exists():
            raise FileExistsError(f"{args.out / name} exists; refusing to overwrite")
    XC.verify_model_files(args.cache)
    import torch
    if not torch.cuda.is_available():
        raise C5.Stop("STOP: CUDA not available (no CPU fallback)")
    from rag_step1.gold import load_dev_gold
    from rag_gold_v2.__main__ import dev_hard_negatives

    def fail(kind, detail):
        write_json(args.out / "final-gate-failed.json", {"kind": kind, "detail": detail, "preflight": log,
                                                         "holdout_read": holdout_read})
        raise C5.Stop(f"STOP: {kind}")

    log, stages, holdout_read = [], [], False
    corpus, docs, fp, dv, reference = XC.load_read_only_corpus(args.env_file)
    qvec_c1 = np.load(paths["c1_vectors_file"])
    vmeta = json.loads((args.expc_dir / "C1-vectors.meta.json").read_text(encoding="utf-8"))
    vbad = XC.meta_problems(vmeta, "C1", qvec_c1, fp, dv) + XC.vector_problems(qvec_c1, len(corpus.chunks))
    if vbad:
        fail("Qwen C1 vector fingerprint", vbad)
    meta = doc_master(args.gold)
    hard = dev_hard_negatives(args.gold)
    dev_sets = {"dev30": [{"id": q.query_id, "query": q.query, "query_type": q.query_type, "relevant": sorted(q.relevant_documents),
                           "hard_negatives": hard[q.query_id], "filters": q.metadata_filters}
                          for q in load_dev_gold(args.gold).queries],
                "challenge": load_challenge(args.challenge)}
    ce5 = json.loads(args.ce5_report.read_text(encoding="utf-8"))
    e1 = json.loads(args.e1_report.read_text(encoding="utf-8"))
    expected = json.loads(args.cerrf_expected.read_text(encoding="utf-8"))
    past = json.loads(args.past_holdout.read_text(encoding="utf-8"))

    # ---- phase 1: Dev30 + Challenge with every gate (no holdout row read yet)
    P = Pipeline(corpus, docs, qvec_c1, args, log, stages)
    P.encode([q["query"] for rows in dev_sets.values() for q in rows], "dev+challenge")
    from rag_service.compat import CorpusConfig, check_compatibility
    base, info, gb = P.bases(dev_sets)
    if gb:
        fail("E13 invariants (Dev30/Challenge)", gb)
    scores = P.ce(dev_sets, base, info, "dev+challenge")
    fin = P.finals(dev_sets, base, info, scores)
    gate = []
    for set_name, rows in dev_sets.items():
        for q in rows:
            for s in SCOPES:
                for arm, (a5, v5) in E16_KEY.items():
                    if fin[(set_name, q["id"], s, arm)] != ce5["per_query"][set_name][q["id"]][s][a5][v5]["ranking"]:
                        gate.append(f"{set_name} {q['id']}/{s}: {arm} != E16 {a5}.{v5}")
    for q in dev_sets["dev30"]:
        for s in SCOPES:
            top = base[("dev30", q["id"], s, "bge", "B0")][:TOP_N]
            stored = {x["doc"]: x["rerank_score"] for x in e1["per_query"][q["id"]][s]["e0"]["top10"]}
            if list(stored) != top or max(abs(scores[("dev30", q["id"], s, "B2")][d] - stored[d]) for d in top) > CR.CE_TOLERANCE:
                gate.append(f"dev30 {q['id']}/{s}: B2 CE scores != E1")
            if fin[("dev30", q["id"], s, "B2")][:TOP_N] != expected["per_query"][q["id"]][s]["top10"]:
                gate.append(f"dev30 {q['id']}/{s}: B2 Top10 != CE-RRF expected")
    if gate:
        fail("reproduction gate (Dev30/Challenge)", gate)
    dev_per_query, dev_summary = metrics_for(dev_sets, fin, base, info, scores, docs, meta)

    # ---- phase 2: read Holdout18 once and evaluate with the same code
    holdout_read = True
    holdout_read_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    holdout = parse_holdout(read_holdout_rows(args.gold))
    missing = sorted({d for q in holdout for d in q["relevant"] + q["hard_negatives"]} - set(docs) | (
        {d for q in holdout for d in q["relevant"] + q["hard_negatives"]} - set(meta)))
    if missing:
        fail("holdout label documents missing from corpus/master", missing)
    hsets = {"holdout18": holdout}
    P.encode([q["query"] for q in holdout], "holdout18")
    hbase, hinfo, hb = P.bases(hsets)
    if hb:
        fail("E13 invariants (Holdout18)", hb)
    hscores = P.ce(hsets, hbase, hinfo, "holdout18")
    hfin = P.finals(hsets, hbase, hinfo, hscores)
    cons = []
    for q in holdout:
        for s in SCOPES:
            pq = past["per_query_holdout"][q["id"]][s]
            for arm, key in (("B0", "e0"), ("B2", "cerrf")):
                if hfin[("holdout18", q["id"], s, arm)][:TOP_N] != [x["doc"] for x in pq[key]["top10"]]:
                    cons.append(f"{q['id']}/{s}: {arm} Top10 != E5 holdout_final {key}")
    if cons:
        fail("consistency with E5 holdout_final", cons)
    h_per_query, h_summary = metrics_for(hsets, hfin, hbase, hinfo, hscores, docs, meta)

    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "status": "re-validation on Holdout18 already used once (E5, 2026-11-09); not blind, not independent",
              "code_sha256": code_hashes(), "inputs_sha256": INPUTS,
              "corpus": {"chunks": len(corpus.chunks), "documents": len(docs), "input_fingerprint": fp, "doc_versions_sha256": dv},
              "gold": {"sha256": INPUTS["gold_xlsx"], "dev": len(dev_sets["dev30"]), "holdout": len(holdout),
                       "holdout_label_fingerprint": label_fingerprint(holdout), "holdout_read_at": holdout_read_at},
              "gates": {"dev30_challenge_vs_e16_all_arms": "passed", "b2_ce_vs_e1_and_expected": "passed",
                        "qwen_c1_fingerprint": "passed", "holdout_b0_b2_top10_vs_e5": "passed"},
              "gpu": gpu_info(), "stages": stages, "preflight": log,
              "latency_note": "GPU experiment values; not production response times (production: CPU, no CE)",
              "db_writes": False, "re_embedded": False, "acl_verified": False, "python": platform.python_version(),
              "summary": {"dev30": dev_summary["dev30"], "challenge13": dev_summary["challenge"], "holdout18": h_summary["holdout18"]},
              "per_query": {"dev30": dev_per_query["dev30"], "challenge13": dev_per_query["challenge"],
                            "holdout18": h_per_query["holdout18"]},
              "total_s": round(time.perf_counter() - t_start, 3)}
    write_json(args.out / "final-report.json", report)
    print(json.dumps({"gates": report["gates"], "gold": report["gold"],
                      "holdout18": {s: report["summary"]["holdout18"][s]["metrics"] for s in SCOPES}}, ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=ROOT / "storage/rag/final-holdout/config.json")
    r = sub.add_parser("run")
    r.add_argument("--config", type=Path, default=ROOT / "storage/rag/final-holdout/config.json")
    r.add_argument("--sha256", required=True)
    for a in ("--env-file", "--gold", "--challenge", "--e1-report", "--cerrf-expected", "--ce5-report", "--past-holdout",
              "--expc-dir"):
        r.add_argument(a, type=Path, required=True)
    r.add_argument("--cache", required=True)
    r.add_argument("--out", type=Path, default=ROOT / "storage/rag/final-holdout")
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
