"""Gold v2 E13 experiment: AutoRAG-style score fusion (B0, B1, B2a, B2, B3, B4) over the E0 candidates, Dev30 only.

  $env:PYTHONPATH='ai;backend'
  python -m rag_gold_v2.fusion freeze --out storage/rag/gold-v2/fusion/config.json
  $env:HF_HUB_OFFLINE='1'
  python -m rag_gold_v2.fusion run --sha256 <hex> --env-file .env.rag-local --gold <xlsx> --cache <hf hub> \
      --out storage/rag/gold-v2/fusion [--allow-battery]

Pre-registered (frozen with the sha256 of this file and rag_gold_v2/__main__.py):
- Shared per (query, Scope): Scope mask first (rag_step2.scope); full chunk scores once per retriever
  (BM25 = Bm25Index.scores, Dense = stored vectors @ query vector, i.e. cosine); document raw score
  s_r(d) = max over the document's allowed chunks; L_r = documents in retriever r's top-50 chunk list (E0);
  candidate set C = L_bm25 | L_dense (the E0 candidates). Every arm uses exactly these values.
- B0  E0 hybrid_doc (document RRF k=60) via Retriever.rank_chunks, unchanged.
- B1  legacy AutoRAG hybrid_cc: min-max over each retriever's own list L_r; a document absent from L_r gets 0.
- B2a min-max range over C using real scores; documents absent from L_r still get 0 in the fusion.
- B2  min-max over C with real (imputed) scores for every candidate (AutoRAG v0.2.11 get_scores_by_ids idea).
- B3  DBSF over C with real scores: (s - (mu - 3 sd)) / (6 sd), population sd, no clipping.
- B4  TMM over C with real scores: (s - theta_r) / (max_C - theta_r), theta_bm25 = 0, theta_dense = -1.
- Fusion F = w * n_dense + (1 - w) * n_bm25 with w = 0.5 fixed (no weight search).
- Degenerate denominator (max == min, max == theta, sd == 0): that retriever contributes 0 for every candidate
  (AutoRAG divides by zero and yields NaN/inf; deliberately different, recorded in the config).
- Ties: (-F, best document rank in either top-50 list, representative chunk position) as E0.
- Gates (stop before metrics): config + code hashes; B0 == committed E0 reference (Top 10 + metrics);
  C == the documents of B0; s_r(d) == list score for documents in L_r; s_r(d) <= the last list score for
  documents outside L_r; doc_key <-> document version one-to-one; no NaN/inf in normalized scores.
- Power: AC required unless --allow-battery; samples at start, every 10 queries and end. A run with any
  battery sample is marked latency_valid_for_judgement = false. Latency is recorded raw, no thresholds.
Never: Holdout rows (incl. G036), DB writes, re-indexing, re-embedding, Gold edits, weight tuning, reranker.
ACL is not verified by this offline evaluation (search ACL format TBD; offline_no_acl, like E0).
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from math import comb
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time

import numpy as np

from rag_gold_v2.__main__ import (DEPTH, EXPERIMENT, KS, REFERENCE_PATH, ROOT, SCOPES, TorchEncoder,
                                  compare_to_reference, dev_hard_negatives, gpu_info, query_metrics, sha256_file,
                                  write_json)

CONFIG_VERSION = "gold-v2-e13-fusion-v1"
E0_CONFIG_SHA256 = "fb94c546f64ea07c71b67ccaa0489e93614af14aac2ab4580cf7a30717a8f7de"
ARMS = ("B0", "B1", "B2a", "B2", "B3", "B4")
SCORE_ARMS = ARMS[1:]
RETRIEVERS = ("bm25", "dense")
WEIGHT_DENSE = 0.5
THETA = {"bm25": 0.0, "dense": -1.0}
ARM_SPEC = {  # (normalization, range domain, documents absent from L_r)
    "B1": ("mm", "own_list", "zero"),
    "B2a": ("mm", "candidates", "zero"),
    "B2": ("mm", "candidates", "real_score"),
    "B3": ("dbsf", "candidates", "real_score"),
    "B4": ("tmm", "candidates", "real_score"),
}
TOP_N = 10
FOCUS_QUERIES = ("G006",)  # Dev30 single-list failure; G036 is Holdout18 and never evaluated here
PAIRS = (("B0", "B1"), ("B0", "B2a"), ("B0", "B2"), ("B0", "B3"), ("B0", "B4"),
         ("B1", "B2a"), ("B2a", "B2"), ("B2", "B3"), ("B2", "B4"))
# Direction of every compared metric: True = higher is better. HN metrics: a DECREASE is an improvement.
HIGHER_IS_BETTER = {"recall@5": True, "mrr@5": True, "ndcg@5": True, "recall@10": True, "mrr@10": True,
                    "ndcg@10": True, "hn_all@5": False, "hn_all@10": False, "hn_above_first_relevant": False}
POWER_SAMPLE_EVERY = 10
FUSION_REPEATS = 5
CODE_FILES = ("ai/rag_gold_v2/fusion.py", "ai/rag_gold_v2/__main__.py")


# ---------- pure functions (unit-tested without DB, model or torch) ----------

def normalize(method: str, values, theta: float = 0.0) -> np.ndarray:
    """AutoRAG legacy hybrid_cc formulas; a zero/negative denominator returns all zeros instead of NaN/inf."""
    x = np.asarray(values, dtype=np.float64)
    if x.size == 0:
        return x
    if method == "mm":
        low, high = float(x.min()), float(x.max())
    elif method == "tmm":
        low, high = float(theta), float(x.max())
    elif method == "dbsf":
        mean, sd = float(x.mean()), float(x.std())  # population sd, as np.std in AutoRAG
        low, high = mean - 3 * sd, mean + 3 * sd
    else:
        raise ValueError(f"unknown normalization {method!r}")
    if not high - low > 0:
        return np.zeros_like(x)
    return (x - low) / (high - low)


def arm_scores(arm: str, candidates: list[str], raw: dict, in_list: dict, weight: float = WEIGHT_DENSE) -> dict:
    """raw[r][d]: real document score for every candidate; in_list[r]: documents of retriever r's top-50 list.
    Returns {doc: {"n_bm25", "n_dense", "fused"}} for every candidate."""
    method, domain, absent = ARM_SPEC[arm]
    norm = {}
    for r in RETRIEVERS:
        theta = THETA[r]
        if domain == "own_list":
            docs = [d for d in candidates if d in in_list[r]]
            values = normalize(method, [raw[r][d] for d in docs], theta)
            got = dict(zip(docs, values))
            norm[r] = {d: float(got.get(d, 0.0)) for d in candidates}
        else:
            values = normalize(method, [raw[r][d] for d in candidates], theta)
            norm[r] = {d: (float(v) if absent == "real_score" or d in in_list[r] else 0.0)
                       for d, v in zip(candidates, values)}
    out = {}
    for d in candidates:
        fused = weight * norm["dense"][d] + (1 - weight) * norm["bm25"][d]
        out[d] = {"n_bm25": norm["bm25"][d], "n_dense": norm["dense"][d], "fused": fused}
    return out


def order_documents(fused: dict, best: dict) -> list[str]:
    """fused: {doc: score}; best: {doc: (best list rank, representative chunk position)}. E0 tie rule."""
    return sorted(fused, key=lambda d: (-fused[d], best[d][0], best[d][1]))


def list_documents(ranked_chunks: list[tuple[int, float]], doc_of) -> list[tuple[str, int, float]]:
    """[(doc, first chunk position, list score)] in first-appearance order (= E0 document rank)."""
    out, seen = [], set()
    for position, score in ranked_chunks:
        d = doc_of(position)
        if d not in seen:
            seen.add(d)
            out.append((d, position, float(score)))
    return out


def best_rank_position(lists: dict) -> dict:
    """lists[r] = list_documents(...); {doc: (best rank over lists, chunk position of that best entry)}."""
    best = {}
    for entries in lists.values():
        for rank, (d, position, _) in enumerate(entries, 1):
            if d not in best or (rank, position) < best[d]:
                best[d] = (rank, position)
    return best


def imputation_violations(raw: dict, lists: dict, tol: float = 1e-9) -> list[str]:
    """In-list documents must carry their list score; absent ones must not beat the last list score."""
    bad = []
    for r, entries in lists.items():
        scores = {d: s for d, _, s in entries}
        floor = min(scores.values()) if scores else float("inf")
        for d, s in raw[r].items():
            if d in scores and abs(s - scores[d]) > tol:
                bad.append(f"{r}:{d} raw {s} != list {scores[d]}")
            if d not in scores and s > floor + tol:
                bad.append(f"{r}:{d} imputed {s} > last list score {floor}")
    return bad


def hn_above_first_relevant(ranking: list[str], relevant, hard_negatives, k: int = TOP_N) -> int:
    top = ranking[:k]
    rel, hn = set(relevant), set(hard_negatives)
    first = next((i for i, d in enumerate(top) if d in rel), len(top))
    return sum(1 for d in top[:first] if d in hn)


def hn_margin(ranking: list[str], relevant, hard_negatives):
    """best HN rank - first relevant rank over the full ranking (positive = HN below the first relevant)."""
    pos = {d: i + 1 for i, d in enumerate(ranking)}
    rel = [pos[d] for d in relevant if d in pos]
    hn = [pos[d] for d in hard_negatives if d in pos]
    return (min(hn) - min(rel)) if rel and hn else None


def sign_test(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    return round(min(1.0, 2 * sum(comb(n, i) for i in range(min(wins, losses) + 1)) / 2 ** n), 4)


def bootstrap_ci(deltas, n=10000, seed=0):
    d = np.asarray(deltas, dtype=float)
    rng = np.random.default_rng(seed)
    means = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def paired_compare(base: dict, other: dict, ids: list[str], metric: str) -> dict:
    """Direction-aware: 'better' / 'worse' follow HIGHER_IS_BETTER (an HN decrease is 'better')."""
    sign = 1 if HIGHER_IS_BETTER[metric] else -1
    d = [other[i][metric] - base[i][metric] for i in ids]
    better = [i for i, x in zip(ids, d) if sign * x > 1e-12]
    worse = [i for i, x in zip(ids, d) if sign * x < -1e-12]
    return {"delta": round(statistics.fmean(d), 4), "higher_is_better": HIGHER_IS_BETTER[metric],
            "better": better, "worse": worse, "sign_test_p": sign_test(len(better), len(worse)),
            "bootstrap95_delta": bootstrap_ci(d)}


def top_k_moves(base: list[str], other: list[str], tags: dict, k: int = 5) -> dict:
    b, o = set(base[:k]), set(other[:k])
    return {"entered": [(d, tags.get(d, "")) for d in other[:k] if d not in b],
            "left": [(d, tags.get(d, "")) for d in base[:k] if d not in o]}


def latency_stats(values: list[float]) -> dict:
    o = sorted(values)
    return {"n": len(o), "p50_ms": round(statistics.median(o), 4), "p95_ms": round(o[max(0, round(.95 * len(o)) - 1)], 4),
            "max_ms": round(o[-1], 4)}


def power_status() -> dict:
    """Windows GetSystemPowerStatus via ctypes (no extra dependency); None fields elsewhere."""
    out = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ac_online": None,
           "battery_percent": None, "battery_flag": None, "source": None}
    if sys.platform != "win32":
        out["source"] = "unsupported platform"
        return out
    import ctypes

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

    s = SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
        out["source"] = "GetSystemPowerStatus failed"
        return out
    out.update(ac_online={0: False, 1: True}.get(s.ACLineStatus), battery_flag=int(s.BatteryFlag),
               battery_percent=None if s.BatteryLifePercent == 255 else int(s.BatteryLifePercent),
               saver_on=bool(s.SystemStatusFlag), source="GetSystemPowerStatus")
    return out


def decode_console(data: bytes | None) -> str | None:
    """powercfg prints in the console code page (e.g. CP949), not UTF-8; never raise on decoding."""
    if not data:
        return None
    for encoding in ("utf-8", "cp949", "mbcs"):
        try:
            return data.decode(encoding).strip() or None
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace").strip() or None


def power_scheme() -> str | None:
    try:
        r = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, timeout=5)
        return decode_console(r.stdout)
    except (OSError, subprocess.SubprocessError):
        return None


def latency_valid(samples: list[dict]) -> bool:
    return bool(samples) and all(s.get("ac_online") is True for s in samples)


def code_hashes() -> dict:
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in CODE_FILES}


def frozen_config() -> dict:
    return {"version": CONFIG_VERSION, "gold": "Gold Set v2 (reviewed), split=dev only (30)", "experiment": EXPERIMENT,
            "code_sha256": code_hashes(), "e0_config_sha256": E0_CONFIG_SHA256,
            "shared": {"scope": "mask first (rag_step2.scope)", "chunk_scores": "BM25 Bm25Index.scores; dense cosine",
                       "document_raw_score": "max over the document's allowed chunks", "lists": f"top {DEPTH} chunks",
                       "candidates": "C = documents of the BM25 list | documents of the dense list (E0 candidates)"},
            "arms": {"B0": "E0 hybrid_doc document RRF k=60 (Retriever.rank_chunks)",
                     **{a: {"normalization": m, "range": dom, "absent_from_own_list": ab} for a, (m, dom, ab) in ARM_SPEC.items()}},
            "weight_dense": WEIGHT_DENSE, "weight_search": False, "theta": THETA,
            "degenerate_denominator": "all zeros for that retriever (AutoRAG: NaN/inf)", "dbsf_clipping": False,
            "ties": "(-F, best document rank in either list, representative chunk position)",
            "gates": ["hashes", "B0 == committed E0 reference", "C == B0 documents", "in-list raw == list score",
                      "imputed <= last list score", "doc_key one-to-one with document version", "finite normalized"],
            "metrics": ["recall/mrr/ndcg/hit @5 @10", "hn_all@5/@10", "hn_above_first_relevant", "hn_margin"],
            "higher_is_better": HIGHER_IS_BETTER, "pairs": [list(p) for p in PAIRS], "focus_queries": list(FOCUS_QUERIES),
            "power": {"ac_required_unless_allow_battery": True, "sample_every_queries": POWER_SAMPLE_EVERY,
                      "battery_run": "recorded; latency not usable for performance judgement"},
            "latency": f"raw per query (encode, E0 retrieval, shared scoring, fusion median of {FUSION_REPEATS}); no thresholds",
            "acl": "not verified (offline_no_acl; search ACL format TBD)", "excluded_queries": [],
            "not_used": ["Holdout18 rows incl. G036", "RAG검증연결 sheet", "weight search", "reranker",
                         "approval/version/date/disclosure in ranking", "DB writes", "re-embedding"]}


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
    power = [power_status() | {"at": "start"}]
    if power[0]["ac_online"] is not True and not args.allow_battery:
        raise SystemExit(f"STOP: not on AC power ({power[0]}). Connect AC or pass --allow-battery "
                         "(latency of such a run is not usable for performance judgement).")
    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    if json.loads(args.config.read_text(encoding="utf-8")) != json.loads(json.dumps(frozen_config(), sort_keys=True)):
        raise ValueError("code differs from the frozen config")
    for name in ("fusion-report.json", "fusion-gate-failed.json"):
        if (args.out / name).exists():
            raise FileExistsError(f"{args.out / name} exists; refusing to overwrite")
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
    if gold_sha != reference["gold_sha256"]:
        raise ValueError("Gold file differs from the E0 reference")
    queries = list(load_dev_gold(args.gold).queries)
    if len(queries) != 30 or any(q.split != "dev" for q in queries):
        raise ValueError("Gold v2 dev 30 only")
    hard = dev_hard_negatives(args.gold)
    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    encoder = TorchEncoder(PINNED_REVISION, device, args.cache)
    cc = CorpusConfig(reference["corpus"]["model_tag"], "structure-v1-800")
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], EXPERIMENT, cc.model_tag)
    compat = check_compatibility(cc, encoder, corpus)
    chunks = corpus.chunks
    keys_by_ref = {}
    for ch in chunks:
        keys_by_ref.setdefault(ch.document.ref, set()).add(ch.document.doc_key)
    refs_by_key = {}
    for ref, keys in keys_by_ref.items():
        for k in keys:
            refs_by_key.setdefault(k, set()).add(ref)
    if any(len(v) != 1 for v in keys_by_ref.values()) or any(len(v) != 1 for v in refs_by_key.values()):
        raise SystemExit("STOP: doc_key is not one-to-one with document versions")
    doc_of = lambda p: chunks[p].document.doc_key  # noqa: E731
    doc_positions = {}
    for p, ch in enumerate(chunks):
        doc_positions.setdefault(ch.document.doc_key, []).append(p)
    doc_positions = {d: np.array(v) for d, v in doc_positions.items()}
    docs = {ch.document.doc_key: ch.document for ch in chunks}

    qvec, encode_ms = {}, {}
    for q in queries:
        if device == "cuda":
            torch.cuda.synchronize()
        s0 = time.perf_counter()
        qvec[q.query] = encoder.encode_query(q.query)
        if device == "cuda":
            torch.cuda.synchronize()
        encode_ms[q.query_id] = (time.perf_counter() - s0) * 1000
    retriever = Retriever(corpus, lambda s: qvec[s])

    meta, per_query, diag, gate_bad = {}, {}, {}, []
    lat = {"e0_retrieval_ms": {s: [] for s in SCOPES}, "shared_scoring_ms": {s: [] for s in SCOPES},
           **{f"fusion_{a}_ms": {s: [] for s in SCOPES} for a in SCORE_ARMS}}
    raw_latency = {}
    for qi, q in enumerate(queries):
        if qi and qi % POWER_SAMPLE_EVERY == 0:
            power.append(power_status() | {"at": f"before query {qi + 1}"})
        gscope, _ = scope_from_gold(q.metadata_filters)
        rel, hn = sorted(q.relevant_documents), sorted(hard[q.query_id])
        hn_scope = sorted(h for h in hn if gscope.allows(docs[h]))
        meta[q.query_id] = {"query_type": q.query_type, "relevant": rel, "hard_negatives": hn, "hn_scope": hn_scope}
        per_query[q.query_id] = dict(meta[q.query_id])
        diag[q.query_id] = {}
        raw_latency[q.query_id] = {"encode_ms": round(encode_ms[q.query_id], 4)}
        tags = {**{d: "HN" for d in hn}, **{d: "RELEVANT" for d in rel}}
        for s in SCOPES:
            scope = UNRESTRICTED if s == "off" else gscope
            s0 = time.perf_counter()
            b0_chunks = retriever.rank_chunks(q.query, "hybrid_doc", scope, DEPTH)
            e0_ms = (time.perf_counter() - s0) * 1000
            s0 = time.perf_counter()
            allowed = retriever.allowed(scope)
            full = {"bm25": retriever.bm25.scores(tokenize(q.query)),
                    "dense": retriever.vectors @ np.asarray(qvec[q.query], dtype=np.float32).reshape(-1)}
            lists = {r: list_documents(retriever.rank_chunks(q.query, r, scope, DEPTH), doc_of) for r in RETRIEVERS}
            in_list = {r: {d for d, _, _ in lists[r]} for r in RETRIEVERS}
            candidates = sorted(in_list["bm25"] | in_list["dense"])
            allowed_docs = [d for d, pos in doc_positions.items() if allowed[pos].all()]
            raw_all = {r: {d: float(full[r][doc_positions[d]].max()) for d in allowed_docs} for r in RETRIEVERS}
            raw = {r: {d: raw_all[r][d] for d in candidates} for r in RETRIEVERS}
            best = best_rank_position(lists)
            shared_ms = (time.perf_counter() - s0) * 1000
            b0 = [d for d, _, _ in list_documents(b0_chunks, doc_of)]
            if set(b0) != set(candidates):
                gate_bad.append(f"{q.query_id}/{s}: candidate set differs from B0 documents")
            gate_bad += [f"{q.query_id}/{s}: {x}" for x in imputation_violations(raw, lists)]
            rankings, detail = {"B0": b0}, {}
            for arm in SCORE_ARMS:
                times = []
                for _ in range(FUSION_REPEATS):
                    s1 = time.perf_counter()
                    sc = arm_scores(arm, candidates, raw, in_list)
                    order = order_documents({d: v["fused"] for d, v in sc.items()}, best)
                    times.append((time.perf_counter() - s1) * 1000)
                if not all(np.isfinite([v[k] for v in sc.values() for k in ("n_bm25", "n_dense", "fused")])):
                    gate_bad.append(f"{q.query_id}/{s}/{arm}: non-finite normalized score")
                rankings[arm], detail[arm] = order, sc
                lat[f"fusion_{arm}_ms"][s].append(statistics.median(times))
                raw_latency[q.query_id][f"{s}.fusion_{arm}_ms"] = [round(t, 4) for t in times]
            lat["e0_retrieval_ms"][s].append(e0_ms)
            lat["shared_scoring_ms"][s].append(shared_ms)
            raw_latency[q.query_id][f"{s}.e0_retrieval_ms"] = round(e0_ms, 4)
            raw_latency[q.query_id][f"{s}.shared_scoring_ms"] = round(shared_ms, 4)
            bm_docs, de_docs = [d for d, _, _ in lists["bm25"]], [d for d, _, _ in lists["dense"]]
            per_query[q.query_id][s] = {}
            for arm, ranking in rankings.items():
                m = query_metrics(ranking, rel, hn, hn_scope, bm_docs, de_docs)
                m["hn_above_first_relevant"] = hn_above_first_relevant(ranking, rel, hn)
                m["hn_margin"] = hn_margin(ranking, rel, hn)
                m["top10"] = [{"doc": d, "tag": tags.get(d, "")} for d in ranking[:TOP_N]]
                m["ranking"] = ranking
                per_query[q.query_id][s][arm] = m
            full_rank = {r: {d: i + 1 for i, d in enumerate(sorted(allowed_docs, key=lambda d: (-raw_all[r][d], doc_positions[d][0])))}
                         for r in RETRIEVERS}
            watch = set(rel) | set(hn) | {d for rk in rankings.values() for d in rk[:TOP_N]}
            list_rank = {r: {d: i + 1 for i, (d, _, _) in enumerate(lists[r])} for r in RETRIEVERS}
            diag[q.query_id][s] = {
                d: {"tag": tags.get(d, ""), "in_candidates": d in candidates,
                    **{f"raw_{r}": raw_all[r].get(d) for r in RETRIEVERS},
                    **{f"full_rank_{r}": full_rank[r].get(d) for r in RETRIEVERS},
                    **{f"list_rank_{r}": list_rank[r].get(d) for r in RETRIEVERS},
                    **{f"imputed_{r}": d in candidates and d not in in_list[r] for r in RETRIEVERS},
                    "arms": {a: {**({k: round(v, 6) for k, v in detail[a][d].items()} if a in detail and d in detail[a] else {}),
                                 "rank": (rankings[a].index(d) + 1) if d in rankings[a] else None,
                                 "gap_to_rank5": (round(detail[a][rankings[a][4]]["fused"] - detail[a][d]["fused"], 6)
                                                  if a in detail and d in detail[a] and len(rankings[a]) >= 5 else None)}
                             for a in ARMS}}
                for d in sorted(watch) if d in docs}
    power.append(power_status() | {"at": "end"})

    e0_like = {"config_sha256": E0_CONFIG_SHA256, "gold_sha256": gold_sha, "stored_model_tag": cc.model_tag,
               "per_query": {i: {s: per_query[i][s]["B0"] for s in SCOPES} for i in per_query}}
    e0_diffs = compare_to_reference(e0_like, reference)
    if e0_diffs or gate_bad:
        write_json(args.out / "fusion-gate-failed.json", {"e0_differences": e0_diffs, "gate_violations": gate_bad[:200],
                                                          "power": power})
        raise SystemExit(f"STOP: gate failed (E0 diffs {len(e0_diffs)}, violations {len(gate_bad)})")

    ids = list(per_query)
    metrics = ["hit@5", "recall@5", "mrr@5", "ndcg@5", "hit@10", "recall@10", "mrr@10", "ndcg@10"]
    summary = {}
    for s in SCOPES:
        cells = {}
        for arm in ARMS:
            rows = [per_query[i][s][arm] for i in ids]
            cells[arm] = {m: round(statistics.fmean(r[m] for r in rows), 4) for m in metrics} | {
                "hn_all@5_total": sum(r["hn_all@5"] for r in rows), "hn_all@10_total": sum(r["hn_all@10"] for r in rows),
                "hn_above_first_relevant_total": sum(r["hn_above_first_relevant"] for r in rows)}
        pairs = {}
        for a, b in PAIRS:
            base = {i: per_query[i][s][a] for i in ids}
            other = {i: per_query[i][s][b] for i in ids}
            pairs[f"{a}->{b}"] = {
                "stats": {m: paired_compare(base, other, ids, m) for m in HIGHER_IS_BETTER},
                "per_query": {i: {"relevant_ranks": [base[i]["relevant_fused_ranks"], other[i]["relevant_fused_ranks"]],
                                  "top5_moves": top_k_moves(base[i]["ranking"], other[i]["ranking"],
                                                            {**{d: "HN" for d in meta[i]["hard_negatives"]},
                                                             **{d: "RELEVANT" for d in meta[i]["relevant"]}})}
                              for i in ids if base[i]["ranking"][:TOP_N] != other[i]["ranking"][:TOP_N]}}
        summary[s] = {"metrics": cells, "pairs": pairs, "latency": {k: latency_stats(v[s]) for k, v in lat.items()}}
    valid = latency_valid(power)
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "code_sha256": code_hashes(), "gold_sha256": gold_sha, "gold_status": "Gold Set v2 reviewed",
              "split": "dev", "holdout_used": False, "excluded_holdout_focus": ["G036"], "db_writes": False,
              "reindexed": False, "re_embedded": False, "acl_verified": False,
              "acl_note": "ACL is not verified in this offline evaluation (search ACL format TBD; offline_no_acl).",
              "device": device, "gpu": gpu_info(), "python": platform.python_version(),
              "compat_min_cosine": compat.min_cosine, "running_model_tag": encoder.spec.model_tag,
              "corpus_model_tag": cc.model_tag, "allow_battery": bool(args.allow_battery), "power": power,
              "power_scheme": power_scheme(), "latency_valid_for_judgement": valid,
              "gates": {"e0_reproduced": True, "violations": 0}, "summary": summary,
              "focus": {q: diag.get(q) for q in FOCUS_QUERIES}, "diagnostics": diag, "raw_latency": raw_latency,
              "total_s": round(time.perf_counter() - t_start, 3), "per_query": per_query}
    write_json(args.out / "fusion-report.json", report)
    print(json.dumps({"gates": "passed", "latency_valid_for_judgement": valid, "power": power,
                      "metrics": {s: summary[s]["metrics"] for s in SCOPES}, "total_s": report["total_s"]},
                     ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=ROOT / "storage/rag/gold-v2/fusion/config.json")
    r = sub.add_parser("run")
    r.add_argument("--config", type=Path, default=ROOT / "storage/rag/gold-v2/fusion/config.json")
    r.add_argument("--sha256", required=True)
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--gold", type=Path, required=True)
    r.add_argument("--cache", required=True)
    r.add_argument("--device", choices=("cpu", "cuda"))
    r.add_argument("--allow-battery", action="store_true")
    r.add_argument("--out", type=Path, default=ROOT / "storage/rag/gold-v2/fusion")
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
