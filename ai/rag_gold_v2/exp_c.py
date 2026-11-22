"""Experiment C (E15): Dense model swap under fixed RRF k=60 — BGE-M3 fp32 (C0) vs Qwen3-Embedding-0.6B fp32 (C1),
fp16 (C1h, secondary). Development sets only: Gold v2 Dev30 + approved Challenge v1.0 (13). Holdout18 never.

  $env:PYTHONPATH='ai;backend'; $env:HF_HUB_OFFLINE='1'
  python -m rag_gold_v2.exp_c freeze --out storage/rag/exp-c/config.json
  python -m rag_gold_v2.exp_c embed --arm C1  --sha256 <cfg> --env-file <env> --cache <hub> --out storage/rag/exp-c
  python -m rag_gold_v2.exp_c embed --arm C1h --sha256 <cfg> --env-file <env> --cache <hub> --out storage/rag/exp-c
  python -m rag_gold_v2.exp_c run --sha256 <cfg> --env-file <env> --gold <xlsx> --cache <hub> --challenge <csv> \
      --e13-dir <fusion>/storage/rag/gold-v2/fusion --e14-dir <challenge-eval>/storage/rag/challenge-v1 --out storage/rag/exp-c

Pre-registered (frozen before any embedding or evaluation; never tuned on results):
- Fixed retrieval: BM25 over the stored index_text, top-50 chunks per retriever, Scope mask first, document grouping by
  first appearance, document RRF k=60 (rag_step2.Retriever "hybrid_doc"), E0 tie rule. Only the dense vectors and the
  query encoder change (Retriever(vectors=...)); Dense-only = documents of the dense top-50 chunk list.
- C0  BGE-M3 @5617a9f6 fp32, stored DB vectors (read-only), query without instruction (as E0).
- C1  Qwen3-Embedding-0.6B @97b0c614 fp32; C1h same in fp16. Documents: chunk.index_text without instruction (prompt "").
      Queries: model-card default prompt "query" (config_sentence_transformers.json), verified verbatim at load.
      Pooling: last token (1_Pooling, include_prompt), L2 Normalize module; tokenizer padding_side=left;
      max_seq_length 8192 and any input longer than 8192 tokens stops the run (no silent truncation); batch 8.
- Qwen corpus vectors are written only to files under --out (never the DB) with model revision, dtype, prompt,
  input fingerprint (ordered doc_key/chunk_index/sha256(index_text)), corpus document-version fingerprint, shape and
  vector sha256; `run` refuses a file whose metadata does not match the current corpus and frozen config.
- Gates before any C1/C1h metric: C0 hybrid_doc rankings == stored E13 B0 (Dev30, both Scopes) and == stored E14 B0
  (Challenge v1.0, both Scopes); embedding file checks; padding-invariance probe (single vs batched cosine).
- Resource preflight for every GPU step: AC power, free RAM >= 4 GiB, free VRAM >= the arm's requirement;
  models are loaded one at a time and released before the next.
- Comparisons: C0->C1 (main), C0->C1h, C1->C1h (precision agreement); direction-aware (HN lower is better).
"""

import argparse
import csv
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

from rag_gold_v2.__main__ import DEPTH, EXPERIMENT, REFERENCE_PATH, ROOT, SCOPES, TorchEncoder, gpu_info, query_metrics, \
    sha256_file, write_json
from rag_gold_v2 import fusion as F
from rag_gold_v2.challenge_eval import doc_master, load_challenge

CONFIG_VERSION = "exp-c-e15-dense-swap-v1"
QWEN_ID = "Qwen/Qwen3-Embedding-0.6B"
QWEN_REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
QWEN_SAFETENSORS_SHA256 = "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd"
QWEN_TOKENIZER_SHA256 = "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a"
QWEN_QUERY_PROMPT = "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"
QWEN_DOCUMENT_PROMPT = ""
QWEN_POOLING = "lasttoken"
MAX_TOKENS = 8192
BATCH_SIZE = 8
DIMENSION = 1024
ARMS = {"C0": {"model": "BAAI/bge-m3", "dtype": "float32", "vectors": "stored DB vectors"},
        "C1": {"model": QWEN_ID, "dtype": "float32", "vectors": "file"},
        "C1h": {"model": QWEN_ID, "dtype": "float16", "vectors": "file"}}
QWEN_ARMS = ("C1", "C1h")
MODES = ("hybrid_doc", "dense")          # RRF k=60 (main) and Dense-only
PAIRS = (("C0", "C1"), ("C0", "C1h"), ("C1", "C1h"))
VRAM_NEED_MIB = {"C0": 3000, "C1": 3500, "C1h": 2000}   # weights + activations headroom (estimates, recorded)
MIN_FREE_RAM_GIB = 4.0
PROBE_SIZE = 8
PROBE_MIN_COSINE = {"float32": 0.9999, "float16": 0.999}
NORM_TOL = 1e-3
CHALLENGE_SHA256 = "5094c01124070474846e77d0db9b7863f28cd3ca8c98dd89dfde84d61e4bec01"
E13_REPORT_SHA256 = "4404424e14702639ac6d3234edf3222eec8a37e7ae73f17cd6973255b6729214"
E14_REPORT_SHA256 = "9dc915f7821e18dc8dcabe302657e2646b8aa1b57fdb4cc8d499a4b84190d5cc"
CODE_FILES = ("ai/rag_gold_v2/exp_c.py", "ai/rag_gold_v2/fusion.py", "ai/rag_gold_v2/challenge_eval.py",
              "ai/rag_gold_v2/__main__.py")
METRICS = ("hit@5", "recall@5", "mrr@5", "ndcg@5", "hit@10", "recall@10", "mrr@10", "ndcg@10")
COMPARED = ("recall@5", "mrr@5", "ndcg@5", "recall@10", "hn_all@5", "hn_above_first_relevant")


# ---------- pure functions (unit-tested without DB/model) ----------

def input_fingerprint(rows) -> str:
    """rows: iterable of (doc_key, chunk_index, index_text) in corpus order."""
    h = hashlib.sha256()
    for doc_key, chunk_index, text in rows:
        h.update(f"{doc_key}\t{chunk_index}\t{hashlib.sha256(text.encode('utf-8')).hexdigest()}\n".encode())
    return h.hexdigest()


def vectors_sha256(v: np.ndarray) -> str:
    a = np.ascontiguousarray(v, dtype=np.float32)
    return hashlib.sha256(a.tobytes()).hexdigest()


def vector_problems(v: np.ndarray, n: int, dim: int = DIMENSION, tol: float = NORM_TOL) -> list[str]:
    bad = []
    if v.shape != (n, dim):
        return [f"shape {v.shape} != {(n, dim)}"]
    if not np.isfinite(v).all():
        bad.append("non-finite values")
    norms = np.linalg.norm(v.astype(np.float64), axis=1)
    if np.abs(norms - 1).max() > tol:
        bad.append(f"L2 norm deviates by {float(np.abs(norms - 1).max()):.2e}")
    return bad


def probe_positions(n: int, k: int = PROBE_SIZE) -> list[int]:
    return sorted({round(i * (n - 1) / (k - 1)) for i in range(k)}) if n > 1 else [0]


def min_row_cosine(a: np.ndarray, b: np.ndarray) -> float:
    a = a / np.linalg.norm(a, axis=1, keepdims=True)
    b = b / np.linalg.norm(b, axis=1, keepdims=True)
    return float((a * b).sum(axis=1).min())


def preflight_decision(ac_online, free_ram_gib, free_vram_mib, need_vram_mib) -> list[str]:
    """Empty list = may run. Any reason = stop and report (never forced)."""
    why = []
    if ac_online is not True:
        why.append(f"not on AC power ({ac_online})")
    if free_ram_gib is None or free_ram_gib < MIN_FREE_RAM_GIB:
        why.append(f"free RAM {free_ram_gib} GiB < {MIN_FREE_RAM_GIB}")
    if free_vram_mib is None or free_vram_mib < need_vram_mib:
        why.append(f"free VRAM {free_vram_mib} MiB < {need_vram_mib}")
    return why


def embedding_meta(arm, vectors, fingerprint, doc_versions) -> dict:
    return {"arm": arm, "model": QWEN_ID, "revision": QWEN_REVISION, "dtype": ARMS[arm]["dtype"],
            "document_prompt": QWEN_DOCUMENT_PROMPT, "query_prompt": QWEN_QUERY_PROMPT, "pooling": QWEN_POOLING,
            "normalize": True, "padding_side": "left", "max_tokens": MAX_TOKENS, "input_text": "chunk.index_text",
            "input_fingerprint": fingerprint, "doc_versions_sha256": doc_versions, "shape": list(vectors.shape),
            "stored_dtype": "float32", "vectors_sha256": vectors_sha256(vectors)}


def meta_problems(meta: dict, arm: str, vectors: np.ndarray, fingerprint: str, doc_versions: str) -> list[str]:
    want = embedding_meta(arm, vectors, fingerprint, doc_versions)
    return [f"{k}: file={meta.get(k)!r} expected={v!r}" for k, v in want.items() if meta.get(k) != v]


def doc_versions_fingerprint(docs: dict) -> str:
    return hashlib.sha256(json.dumps(sorted((d, x.ref.version, x.ref.sha256) for d, x in docs.items())).encode()).hexdigest()


def code_hashes() -> dict:
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in CODE_FILES}


def frozen_config() -> dict:
    return {"version": CONFIG_VERSION, "code_sha256": code_hashes(), "arms": ARMS, "modes": list(MODES),
            "fixed": {"bm25": "stored index_text", "depth": DEPTH, "rrf_k": 60, "scope": "mask first (rag_step2.scope)",
                      "grouping": "document by first appearance", "ties": "E0 rule (Retriever._document_rrf)"},
            "qwen": {"id": QWEN_ID, "revision": QWEN_REVISION, "safetensors_sha256": QWEN_SAFETENSORS_SHA256,
                     "tokenizer_sha256": QWEN_TOKENIZER_SHA256, "query_prompt": QWEN_QUERY_PROMPT,
                     "document_prompt": QWEN_DOCUMENT_PROMPT, "pooling": QWEN_POOLING, "normalize": True,
                     "padding_side": "left", "max_tokens": MAX_TOKENS, "truncation": "forbidden (stop)",
                     "batch_size": BATCH_SIZE, "input_text": "chunk.index_text", "attention": "library default"},
            "c0": "BGE-M3 fp32 via rag_gold_v2.__main__.TorchEncoder + stored vectors; query without instruction",
            "gates": ["C0 == E13 B0 rankings (Dev30, off/on)", "C0 == E14 B0 rankings (Challenge, off/on)",
                      "embedding metadata == current corpus/config", "vectors finite, L2 norm 1 (+-1e-3), shape",
                      "padding probe min cosine >= " + json.dumps(PROBE_MIN_COSINE)],
            "preflight": {"ac": True, "min_free_ram_gib": MIN_FREE_RAM_GIB, "vram_need_mib": VRAM_NEED_MIB,
                          "sequential_model_loading": True},
            "inputs": {"challenge_csv_sha256": CHALLENGE_SHA256, "e13_report_sha256": E13_REPORT_SHA256,
                       "e14_report_sha256": E14_REPORT_SHA256},
            "pairs": [list(p) for p in PAIRS], "higher_is_better": {m: F.HIGHER_IS_BETTER[m] for m in COMPARED},
            "sets": "Dev30 + Challenge v1.0: development sets only; not an independent holdout",
            "not_used": ["Holdout18", "custom instruction", "instruction/fusion tuning", "DB writes", "re-indexing",
                         "reranker", "B1-B4 fusion arms"],
            "acl": "not verified (offline_no_acl)"}


# ---------- runtime helpers ----------

def free_ram_gib() -> float | None:
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        s = MEMORYSTATUSEX(); s.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
            return None
        return round(s.ullAvailPhys / 2**30, 2)
    except (AttributeError, OSError):
        return None


def free_vram_mib() -> int | None:
    import torch
    if not torch.cuda.is_available():
        return None
    free, _ = torch.cuda.mem_get_info()
    return int(free // 2**20)


def preflight(arm: str, log: list) -> None:
    p = F.power_status()
    rec = {"arm": arm, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ac_online": p["ac_online"],
           "battery_percent": p["battery_percent"], "free_ram_gib": free_ram_gib(), "free_vram_mib": free_vram_mib(),
           "need_vram_mib": VRAM_NEED_MIB[arm]}
    rec["stop_reasons"] = preflight_decision(rec["ac_online"], rec["free_ram_gib"], rec["free_vram_mib"], rec["need_vram_mib"])
    log.append(rec)
    if rec["stop_reasons"]:
        raise SystemExit(f"STOP before {arm}: {rec['stop_reasons']}")


def release() -> None:
    """Call after the caller has dropped its own references (``del model``); a ``del`` inside this function would only
    remove the local name and free nothing (the experiment-A defect)."""
    import torch
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


class QwenEncoder:
    """Qwen3-Embedding via sentence-transformers with every setting pinned and verified."""

    def __init__(self, arm: str, cache: str, device: str = "cuda"):
        import torch
        from sentence_transformers import SentenceTransformer
        dtype = {"float32": torch.float32, "float16": torch.float16}[ARMS[arm]["dtype"]]
        self.model = SentenceTransformer(QWEN_ID, revision=QWEN_REVISION, device=device, cache_folder=cache,
                                         local_files_only=True, trust_remote_code=False,
                                         model_kwargs={"dtype": dtype},
                                         processor_kwargs={"padding_side": "left"})  # ST 5.x name of tokenizer_kwargs
        self.model.max_seq_length = MAX_TOKENS
        got = next(self.model.parameters()).dtype
        if got != dtype:
            raise SystemExit(f"STOP: loaded dtype {got} != {dtype}")
        if self.model.prompts.get("query") != QWEN_QUERY_PROMPT or self.model.prompts.get("document", "") != QWEN_DOCUMENT_PROMPT:
            raise SystemExit("STOP: model-card prompts differ from the frozen config")
        if self.model.tokenizer.padding_side != "left":
            raise SystemExit("STOP: tokenizer padding_side is not left")
        pooling = self.model[1]
        if not getattr(pooling, "pooling_mode_lasttoken", False) and getattr(pooling, "pooling_mode", None) != "lasttoken":
            raise SystemExit("STOP: pooling is not last-token")

    def _check_length(self, texts, prompt):
        lengths = self.model.tokenizer([prompt + t for t in texts], truncation=False, padding=False)["input_ids"]
        if max(len(x) for x in lengths) > MAX_TOKENS:
            raise SystemExit("STOP: an input exceeds max_tokens (no silent truncation)")
        return max(len(x) for x in lengths)

    def encode_documents(self, texts, batch_size=BATCH_SIZE) -> np.ndarray:
        self._check_length(texts, QWEN_DOCUMENT_PROMPT)
        return self.model.encode(list(texts), batch_size=batch_size, convert_to_numpy=True, normalize_embeddings=True,
                                 show_progress_bar=False).astype(np.float32)

    def encode_query(self, text) -> np.ndarray:
        self._check_length([text], QWEN_QUERY_PROMPT)
        return self.model.encode([text], prompt_name="query", convert_to_numpy=True, normalize_embeddings=True,
                                 show_progress_bar=False).astype(np.float32)[0]


def load_read_only_corpus(env_file: Path):
    from rag_step1.__main__ import load_environment
    from rag_step2.corpus import load_corpus
    load_environment(env_file)
    reference = json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))
    tag = reference["corpus"]["model_tag"]
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], EXPERIMENT, tag)   # read-only session
    docs = {ch.document.doc_key: ch.document for ch in corpus.chunks}
    fp = input_fingerprint((c.document.doc_key, c.chunk_index, c.index_text) for c in corpus.chunks)
    return corpus, docs, fp, doc_versions_fingerprint(docs), reference


def check_config(args):
    if sha256_file(args.config) != args.sha256:
        raise ValueError("config hash mismatch")
    if json.loads(args.config.read_text(encoding="utf-8")) != json.loads(json.dumps(frozen_config(), sort_keys=True)):
        raise ValueError("code differs from the frozen config")


def verify_model_files(cache: str):
    snap = Path(cache) / "models--Qwen--Qwen3-Embedding-0.6B" / "snapshots" / QWEN_REVISION
    for name, want in (("model.safetensors", QWEN_SAFETENSORS_SHA256), ("tokenizer.json", QWEN_TOKENIZER_SHA256)):
        if sha256_file(snap / name) != want:
            raise SystemExit(f"STOP: {name} sha256 differs from the pinned file")


# ---------- commands ----------

def cmd_freeze(args):
    if args.out.exists():
        raise FileExistsError(f"{args.out} exists; a frozen config is never rewritten")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(frozen_config(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    digest = sha256_file(args.out)
    Path(str(args.out) + ".sha256").write_text(f"{digest}  {args.out.name}\n", encoding="utf-8")
    print(digest)


def cmd_embed(args):
    check_config(args)
    vec_path, meta_path = args.out / f"{args.arm}-vectors.npy", args.out / f"{args.arm}-vectors.meta.json"
    if vec_path.exists() or meta_path.exists():
        raise FileExistsError(f"{vec_path} exists; embedding files are never overwritten")
    verify_model_files(args.cache)
    log = []
    preflight(args.arm, log)
    corpus, docs, fp, dv, _ = load_read_only_corpus(args.env_file)
    texts = [c.index_text for c in corpus.chunks]
    import torch
    t0 = time.perf_counter()
    enc = QwenEncoder(args.arm, args.cache)
    load_s = time.perf_counter() - t0
    torch.cuda.reset_peak_memory_stats()
    t0 = time.perf_counter()
    vectors = enc.encode_documents(texts)
    encode_s = time.perf_counter() - t0
    pos = probe_positions(len(texts))
    single = np.stack([enc.encode_documents([texts[i]], batch_size=1)[0] for i in pos])
    probe_cos = min_row_cosine(single, vectors[pos])
    peak = torch.cuda.max_memory_allocated() // 2**20
    del enc
    release()
    bad = vector_problems(vectors, len(texts))
    if probe_cos < PROBE_MIN_COSINE[ARMS[args.arm]["dtype"]]:
        bad.append(f"padding probe min cosine {probe_cos:.6f}")
    if bad:
        write_json(args.out / f"{args.arm}-embed-failed.json", {"problems": bad, "preflight": log})
        raise SystemExit(f"STOP: embedding checks failed {bad}")
    args.out.mkdir(parents=True, exist_ok=True)
    np.save(vec_path, vectors)
    meta = embedding_meta(args.arm, vectors, fp, dv) | {
        "file_sha256": sha256_file(vec_path), "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "padding_probe_min_cosine": probe_cos, "load_s": round(load_s, 3), "encode_s": round(encode_s, 3),
        "gpu_peak_allocated_mib": int(peak), "preflight": log, "db_writes": False}
    write_json(meta_path, meta)
    print(json.dumps({k: meta[k] for k in ("arm", "shape", "vectors_sha256", "file_sha256", "padding_probe_min_cosine",
                                           "encode_s", "gpu_peak_allocated_mib")}, indent=1))


def doc_ranking(retriever, query, mode, scope, doc_of):
    return [d for d, _, _ in F.list_documents(retriever.rank_chunks(query, mode, scope, DEPTH), doc_of)]


def evaluate(retriever, sets, scope_of, doc_of, docs, meta_master):
    """{set: {qid: {scope: {mode: metrics}}}} for one arm."""
    from rag_step2.scope import UNRESTRICTED
    out = {}
    for name, rows in sets.items():
        out[name] = {}
        for q in rows:
            gscope = scope_of(q)
            hn_scope = sorted(h for h in q["hard_negatives"] if gscope.allows(docs[h]))
            out[name][q["id"]] = {}
            for s in SCOPES:
                scope = UNRESTRICTED if s == "off" else gscope
                out[name][q["id"]][s] = {}
                bm = doc_ranking(retriever, q["query"], "bm25", scope, doc_of)
                de = doc_ranking(retriever, q["query"], "dense", scope, doc_of)
                for mode in MODES:
                    ranking = doc_ranking(retriever, q["query"], mode, scope, doc_of)
                    m = query_metrics(ranking, q["relevant"], q["hard_negatives"], hn_scope, bm, de)
                    m.pop("failures", None)
                    m["hn_above_first_relevant"] = F.hn_above_first_relevant(ranking, q["relevant"], q["hard_negatives"])
                    m["top5"] = ranking[:5]
                    m["ranking"] = ranking
                    out[name][q["id"]][s][mode] = m
    return out


def cmd_run(args):
    t0 = time.perf_counter()
    check_config(args)
    for name in ("exp-c-report.json", "exp-c-gate-failed.json"):
        if (args.out / name).exists():
            raise FileExistsError(f"{args.out / name} exists; refusing to overwrite")
    if sha256_file(args.challenge) != CHALLENGE_SHA256:
        raise ValueError("Challenge CSV differs from approved v1.0")
    e13p, e14p = args.e13_dir / "fusion-report.json", args.e14_dir / "challenge-report.json"
    if sha256_file(e13p) != E13_REPORT_SHA256 or sha256_file(e14p) != E14_REPORT_SHA256:
        raise ValueError("stored E13/E14 reports differ from the recorded hashes")
    verify_model_files(args.cache)
    log = []
    preflight("C0", log)

    from rag_step1.embedding import PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_service.compat import CorpusConfig, check_compatibility
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold
    from rag_gold_v2.__main__ import dev_hard_negatives

    corpus, docs, fp, dv, reference = load_read_only_corpus(args.env_file)
    gold_sha = sha256_file(args.gold)
    if gold_sha != reference["gold_sha256"]:
        raise ValueError("Gold xlsx differs from the E0 reference")
    hard = dev_hard_negatives(args.gold)
    dev = [{"id": q.query_id, "query": q.query, "relevant": sorted(q.relevant_documents),
            "hard_negatives": hard[q.query_id], "filters": q.metadata_filters} for q in load_dev_gold(args.gold).queries]
    challenge = load_challenge(args.challenge)
    sets = {"dev30": dev, "challenge": challenge}
    for q in challenge:
        missing = [d for d in q["relevant"] + q["hard_negatives"] if d not in docs]
        if missing:
            raise SystemExit(f"STOP: {q['id']} label documents missing {missing}")
    scope_of = lambda q: scope_from_gold(q["filters"])[0]  # noqa: E731
    chunks = corpus.chunks
    doc_of = lambda p: chunks[p].document.doc_key  # noqa: E731
    master = doc_master(args.gold)
    texts = [q["query"] for rows in sets.values() for q in rows]
    e13 = json.loads(e13p.read_text(encoding="utf-8"))
    e14 = json.loads(e14p.read_text(encoding="utf-8"))

    # ---- C0 (BGE-M3 fp32, stored vectors) + reproduction gate
    import torch
    bge = TorchEncoder(PINNED_REVISION, "cuda", args.cache)
    compat = check_compatibility(CorpusConfig(reference["corpus"]["model_tag"], "structure-v1-800"), bge, corpus)
    qv = {t: bge.encode_query(t) for t in texts}
    peak = {"C0": torch.cuda.max_memory_allocated() // 2**20}
    del bge
    release()
    results = {"C0": evaluate(Retriever(corpus, lambda s: qv[s]), sets, scope_of, doc_of, docs, master)}
    gate = []
    for qid in e13["per_query"]:
        for s in SCOPES:
            if results["C0"]["dev30"][qid][s]["hybrid_doc"]["ranking"] != e13["per_query"][qid][s]["B0"]["ranking"]:
                gate.append(f"dev30 {qid}/{s}: C0 != E13 B0")
    for qid in e14["per_query"]:
        for s in SCOPES:
            if results["C0"]["challenge"][qid][s]["hybrid_doc"]["ranking"] != e14["per_query"][qid][s]["B0"]["ranking"]:
                gate.append(f"challenge {qid}/{s}: C0 != E14 B0")
    if gate:
        write_json(args.out / "exp-c-gate-failed.json", {"violations": gate, "preflight": log})
        raise SystemExit(f"STOP: C0 reproduction gate failed ({len(gate)})")

    # ---- Qwen arms, one model at a time
    emb = {}
    for arm in QWEN_ARMS:
        vec = np.load(args.out / f"{arm}-vectors.npy")
        meta = json.loads((args.out / f"{arm}-vectors.meta.json").read_text(encoding="utf-8"))
        bad = meta_problems(meta, arm, vec, fp, dv) + vector_problems(vec, len(chunks))
        if meta.get("file_sha256") != sha256_file(args.out / f"{arm}-vectors.npy"):
            bad.append("file sha256 mismatch")
        if bad:
            write_json(args.out / "exp-c-gate-failed.json", {"violations": [f"{arm}: {b}" for b in bad], "preflight": log})
            raise SystemExit(f"STOP: {arm} embedding file check failed")
        preflight(arm, log)
        torch.cuda.reset_peak_memory_stats()
        enc = QwenEncoder(arm, args.cache)
        q_ms = {}
        qvq = {}
        for t in texts:
            torch.cuda.synchronize(); s0 = time.perf_counter()
            qvq[t] = enc.encode_query(t)
            torch.cuda.synchronize(); q_ms[t] = (time.perf_counter() - s0) * 1000
        peak[arm] = torch.cuda.max_memory_allocated() // 2**20
        del enc
        release()
        results[arm] = evaluate(Retriever(corpus, lambda s, d=qvq: d[s], vectors=vec), sets, scope_of, doc_of, docs, master)
        emb[arm] = {"vectors_sha256": meta["vectors_sha256"], "file_sha256": meta["file_sha256"],
                    "query_encode_ms": F.latency_stats(list(q_ms.values())), "corpus_encode_s": meta["encode_s"]}
    if all(a in emb for a in QWEN_ARMS):
        v32, v16 = (np.load(args.out / f"{a}-vectors.npy") for a in QWEN_ARMS)
        emb["C1_vs_C1h_min_cosine"] = min_row_cosine(v32, v16)

    summary = {}
    for name, rows in sets.items():
        ids = [q["id"] for q in rows]
        summary[name] = {}
        for s in SCOPES:
            summary[name][s] = {}
            for mode in MODES:
                cell = {}
                for arm in ARMS:
                    pq = [results[arm][name][i][s][mode] for i in ids]
                    cell[arm] = {m: round(statistics.fmean(r[m] for r in pq), 4) for m in METRICS} | {
                        "hn_all@5_total": sum(r["hn_all@5"] for r in pq),
                        "hn_above_first_relevant_total": sum(r["hn_above_first_relevant"] for r in pq)}
                pairs = {}
                for a, b in PAIRS:
                    base = {i: results[a][name][i][s][mode] for i in ids}
                    other = {i: results[b][name][i][s][mode] for i in ids}
                    pairs[f"{a}->{b}"] = {"stats": {m: F.paired_compare(base, other, ids, m) for m in COMPARED},
                                          "top5_identical": sum(base[i]["top5"] == other[i]["top5"] for i in ids)}
                summary[name][s][mode] = {"metrics": cell, "pairs": pairs}
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "config_sha256": args.sha256,
              "code_sha256": code_hashes(), "gold_xlsx_sha256": gold_sha, "challenge_csv_sha256": CHALLENGE_SHA256,
              "corpus": {"chunks": len(chunks), "documents": len(docs), "input_fingerprint": fp, "doc_versions_sha256": dv},
              "sets": "Dev30 + Challenge v1.0 (development only; not an independent holdout)", "holdout_used": False,
              "db_writes": False, "reindexed": False, "acl_verified": False, "compat_min_cosine_c0": compat.min_cosine,
              "gate": {"c0_reproduced_e13_e14": True}, "embeddings": emb, "gpu": gpu_info(), "gpu_peak_mib": peak,
              "preflight": log, "python": platform.python_version(), "summary": summary, "per_query": results,
              "total_s": round(time.perf_counter() - t0, 3)}
    write_json(args.out / "exp-c-report.json", report)
    print(json.dumps({"gate": report["gate"], "embeddings": emb, "summary": {n: {s: {m: summary[n][s][m]["metrics"]
          for m in MODES} for s in SCOPES} for n in summary}}, ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", type=Path, default=ROOT / "storage/rag/exp-c/config.json")
    for name in ("embed", "run"):
        r = sub.add_parser(name)
        r.add_argument("--config", type=Path, default=ROOT / "storage/rag/exp-c/config.json")
        r.add_argument("--sha256", required=True)
        r.add_argument("--env-file", type=Path, required=True)
        r.add_argument("--cache", required=True)
        r.add_argument("--out", type=Path, default=ROOT / "storage/rag/exp-c")
        if name == "embed":
            r.add_argument("--arm", choices=QWEN_ARMS, required=True)
        else:
            r.add_argument("--gold", type=Path, required=True)
            r.add_argument("--challenge", type=Path, required=True)
            r.add_argument("--e13-dir", type=Path, required=True)
            r.add_argument("--e14-dir", type=Path, required=True)
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "embed": cmd_embed, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
